"""PostgreSQL data access layer (asyncpg).

Prices are stored as integer minor units (cents).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import asyncpg

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id          SERIAL PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price       BIGINT NOT NULL,            -- minor units (cents)
    stock       INTEGER NOT NULL DEFAULT -1, -- -1 = unlimited
    photo_id    TEXT,                        -- Telegram file_id, optional
    is_active   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cart_items (
    user_id     BIGINT NOT NULL,
    product_id  INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity    INTEGER NOT NULL,
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
    id          SERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    username    TEXT,
    total       BIGINT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id    INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id  INTEGER,
    name        TEXT NOT NULL,
    price       BIGINT NOT NULL,
    quantity    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS wallets (
    user_id     BIGINT PRIMARY KEY,
    balance     BIGINT NOT NULL DEFAULT 0   -- minor units (cents)
);

CREATE TABLE IF NOT EXISTS wallet_tx (
    id          SERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    amount      BIGINT NOT NULL,            -- signed: + credit, - debit
    kind        TEXT NOT NULL,             -- topup | spend | bonus | refund
    ref         TEXT,                       -- provider id / order id / tx hash
    created_at  BIGINT NOT NULL
);

-- A payment intent for a wallet top-up, credited only once confirmed.
CREATE TABLE IF NOT EXISTS topups (
    id          TEXT PRIMARY KEY,           -- internal intent id
    user_id     BIGINT NOT NULL,
    method      TEXT NOT NULL,             -- card | paypal | btc | eth | ltc | sol
    amount      BIGINT NOT NULL,            -- credited amount (incl. bonus), cents
    pay_amount  BIGINT NOT NULL,            -- amount the user must pay, cents
    address     TEXT,                       -- crypto deposit address, if any
    crypto_amt  TEXT,                       -- expected crypto amount (decimal string)
    status      TEXT NOT NULL DEFAULT 'pending', -- pending | confirmed | expired
    provider_ref TEXT,                      -- external reference / tx hash
    created_at  BIGINT NOT NULL,
    expires_at  BIGINT
);
"""


@dataclass
class Category:
    id: int
    name: str
    position: int


@dataclass
class Product:
    id: int
    category_id: int
    name: str
    description: str
    price: int
    stock: int
    photo_id: str | None
    is_active: int


@dataclass
class CartLine:
    product_id: int
    name: str
    price: int
    quantity: int

    @property
    def subtotal(self) -> int:
        return self.price * self.quantity


class Database:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=5)
        async with self._pool.acquire() as conn:
            await conn.execute(SCHEMA)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._pool

    # ---- categories ----------------------------------------------------
    async def list_categories(self) -> list[Category]:
        rows = await self.pool.fetch(
            "SELECT id, name, position FROM categories ORDER BY position, name"
        )
        return [Category(r["id"], r["name"], r["position"]) for r in rows]

    async def get_category(self, category_id: int) -> Category | None:
        row = await self.pool.fetchrow(
            "SELECT id, name, position FROM categories WHERE id = $1", category_id
        )
        return Category(row["id"], row["name"], row["position"]) if row else None

    async def add_category(self, name: str, position: int = 0) -> int:
        return await self.pool.fetchval(
            "INSERT INTO categories (name, position) VALUES ($1, $2) RETURNING id",
            name, position,
        )

    async def delete_category(self, category_id: int) -> None:
        await self.pool.execute("DELETE FROM categories WHERE id = $1", category_id)

    # ---- products ------------------------------------------------------
    async def list_products(self, category_id: int, only_active: bool = True) -> list[Product]:
        query = "SELECT * FROM products WHERE category_id = $1"
        if only_active:
            query += " AND is_active = 1"
        query += " ORDER BY name"
        rows = await self.pool.fetch(query, category_id)
        return [self._product(r) for r in rows]

    async def get_product(self, product_id: int) -> Product | None:
        row = await self.pool.fetchrow("SELECT * FROM products WHERE id = $1", product_id)
        return self._product(row) if row else None

    @staticmethod
    def _product(row: asyncpg.Record) -> Product:
        return Product(
            id=row["id"],
            category_id=row["category_id"],
            name=row["name"],
            description=row["description"],
            price=row["price"],
            stock=row["stock"],
            photo_id=row["photo_id"],
            is_active=row["is_active"],
        )

    async def add_product(
        self,
        category_id: int,
        name: str,
        description: str,
        price: int,
        stock: int = -1,
        photo_id: str | None = None,
    ) -> int:
        return await self.pool.fetchval(
            "INSERT INTO products (category_id, name, description, price, stock, photo_id) "
            "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
            category_id, name, description, price, stock, photo_id,
        )

    async def set_product_active(self, product_id: int, active: bool) -> None:
        await self.pool.execute(
            "UPDATE products SET is_active = $1 WHERE id = $2",
            1 if active else 0, product_id,
        )

    async def delete_product(self, product_id: int) -> None:
        await self.pool.execute("DELETE FROM products WHERE id = $1", product_id)

    async def decrement_stock(self, product_id: int, qty: int) -> None:
        # Only touch limited-stock products (stock >= 0); clamp at 0.
        await self.pool.execute(
            "UPDATE products SET stock = GREATEST(stock - $1, 0) "
            "WHERE id = $2 AND stock >= 0",
            qty, product_id,
        )

    # ---- cart ----------------------------------------------------------
    async def add_to_cart(self, user_id: int, product_id: int, qty: int = 1) -> None:
        await self.pool.execute(
            "INSERT INTO cart_items (user_id, product_id, quantity) VALUES ($1, $2, $3) "
            "ON CONFLICT (user_id, product_id) "
            "DO UPDATE SET quantity = cart_items.quantity + EXCLUDED.quantity",
            user_id, product_id, qty,
        )

    async def set_cart_quantity(self, user_id: int, product_id: int, qty: int) -> None:
        if qty <= 0:
            await self.remove_from_cart(user_id, product_id)
            return
        await self.pool.execute(
            "UPDATE cart_items SET quantity = $1 WHERE user_id = $2 AND product_id = $3",
            qty, user_id, product_id,
        )

    async def remove_from_cart(self, user_id: int, product_id: int) -> None:
        await self.pool.execute(
            "DELETE FROM cart_items WHERE user_id = $1 AND product_id = $2",
            user_id, product_id,
        )

    async def clear_cart(self, user_id: int) -> None:
        await self.pool.execute("DELETE FROM cart_items WHERE user_id = $1", user_id)

    async def get_cart(self, user_id: int) -> list[CartLine]:
        rows = await self.pool.fetch(
            "SELECT c.product_id, p.name, p.price, c.quantity "
            "FROM cart_items c JOIN products p ON p.id = c.product_id "
            "WHERE c.user_id = $1 AND p.is_active = 1 ORDER BY p.name",
            user_id,
        )
        return [CartLine(r["product_id"], r["name"], r["price"], r["quantity"]) for r in rows]

    # ---- orders --------------------------------------------------------
    async def create_order(
        self, user_id: int, username: str | None, lines: list[CartLine]
    ) -> int:
        total = sum(line.subtotal for line in lines)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                order_id = await conn.fetchval(
                    "INSERT INTO orders (user_id, username, total, status, created_at) "
                    "VALUES ($1, $2, $3, 'pending', $4) RETURNING id",
                    user_id, username, total, int(time.time()),
                )
                await conn.executemany(
                    "INSERT INTO order_items (order_id, product_id, name, price, quantity) "
                    "VALUES ($1, $2, $3, $4, $5)",
                    [(order_id, ln.product_id, ln.name, ln.price, ln.quantity) for ln in lines],
                )
        return order_id

    async def set_order_status(self, order_id: int, status: str) -> None:
        await self.pool.execute(
            "UPDATE orders SET status = $1 WHERE id = $2", status, order_id
        )

    async def get_order(self, order_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow("SELECT * FROM orders WHERE id = $1", order_id)

    async def list_recent_orders(self, limit: int = 20) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT $1", limit
        )

    async def order_items(self, order_id: int) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            "SELECT product_id, quantity FROM order_items WHERE order_id = $1", order_id
        )

    async def orders_of_user(self, user_id: int, limit: int = 20) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            "SELECT * FROM orders WHERE user_id = $1 ORDER BY created_at DESC LIMIT $2",
            user_id, limit,
        )

    # ---- wallet --------------------------------------------------------
    async def get_balance(self, user_id: int) -> int:
        val = await self.pool.fetchval(
            "SELECT balance FROM wallets WHERE user_id = $1", user_id
        )
        return int(val) if val is not None else 0

    async def _credit(self, conn: asyncpg.Connection, user_id: int, amount: int,
                      kind: str, ref: str | None) -> None:
        """Add `amount` (can be negative) to the balance and log it. Caller holds a tx."""
        await conn.execute(
            "INSERT INTO wallets (user_id, balance) VALUES ($1, $2) "
            "ON CONFLICT (user_id) DO UPDATE SET balance = wallets.balance + $2",
            user_id, amount,
        )
        await conn.execute(
            "INSERT INTO wallet_tx (user_id, amount, kind, ref, created_at) "
            "VALUES ($1, $2, $3, $4, $5)",
            user_id, amount, kind, ref, int(time.time()),
        )

    async def credit_wallet(self, user_id: int, amount: int, kind: str,
                            ref: str | None = None) -> int:
        """Credit the wallet and return the new balance."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await self._credit(conn, user_id, amount, kind, ref)
                return int(await conn.fetchval(
                    "SELECT balance FROM wallets WHERE user_id = $1", user_id
                ))

    async def wallet_history(self, user_id: int, limit: int = 20) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            "SELECT amount, kind, ref, created_at FROM wallet_tx "
            "WHERE user_id = $1 ORDER BY id DESC LIMIT $2",
            user_id, limit,
        )

    async def pay_order_from_balance(
        self, user_id: int, username: str | None, lines: list[CartLine]
    ) -> tuple[bool, int, int | None]:
        """Atomically: check balance >= total, debit, create a paid order.

        Returns (ok, balance_after_or_current, order_id_or_None).
        ok=False means insufficient funds; nothing is changed.
        """
        total = sum(ln.subtotal for ln in lines)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # Lock the wallet row to avoid double-spend under concurrency.
                bal = await conn.fetchval(
                    "SELECT balance FROM wallets WHERE user_id = $1 FOR UPDATE", user_id
                )
                bal = int(bal) if bal is not None else 0
                if bal < total:
                    return (False, bal, None)
                order_id = await conn.fetchval(
                    "INSERT INTO orders (user_id, username, total, status, created_at) "
                    "VALUES ($1, $2, $3, 'paid', $4) RETURNING id",
                    user_id, username, total, int(time.time()),
                )
                await conn.executemany(
                    "INSERT INTO order_items (order_id, product_id, name, price, quantity) "
                    "VALUES ($1, $2, $3, $4, $5)",
                    [(order_id, ln.product_id, ln.name, ln.price, ln.quantity) for ln in lines],
                )
                await self._credit(conn, user_id, -total, "spend", f"order:{order_id}")
                new_bal = int(await conn.fetchval(
                    "SELECT balance FROM wallets WHERE user_id = $1", user_id
                ))
                return (True, new_bal, order_id)

    # ---- top-up intents ------------------------------------------------
    async def create_topup(self, topup_id: str, user_id: int, method: str,
                           amount: int, pay_amount: int, address: str | None,
                           crypto_amt: str | None, expires_at: int | None) -> None:
        await self.pool.execute(
            "INSERT INTO topups (id, user_id, method, amount, pay_amount, address, "
            "crypto_amt, status, provider_ref, created_at, expires_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, 'pending', NULL, $8, $9)",
            topup_id, user_id, method, amount, pay_amount, address, crypto_amt,
            int(time.time()), expires_at,
        )

    async def get_topup(self, topup_id: str) -> asyncpg.Record | None:
        return await self.pool.fetchrow("SELECT * FROM topups WHERE id = $1", topup_id)

    async def list_pending_topups(self, method: str | None = None) -> list[asyncpg.Record]:
        if method:
            return await self.pool.fetch(
                "SELECT * FROM topups WHERE status = 'pending' AND method = $1", method
            )
        return await self.pool.fetch("SELECT * FROM topups WHERE status = 'pending'")

    async def confirm_topup(self, topup_id: str, provider_ref: str | None) -> int | None:
        """Mark a pending top-up confirmed and credit the wallet, once. Idempotent.

        Returns the new balance, or None if it was not pending (already done/expired).
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT * FROM topups WHERE id = $1 FOR UPDATE", topup_id
                )
                if row is None or row["status"] != "pending":
                    return None
                await conn.execute(
                    "UPDATE topups SET status = 'confirmed', provider_ref = $2 WHERE id = $1",
                    topup_id, provider_ref,
                )
                await self._credit(conn, row["user_id"], int(row["amount"]),
                                   "topup", f"{row['method']}:{topup_id}")
                return int(await conn.fetchval(
                    "SELECT balance FROM wallets WHERE user_id = $1", row["user_id"]
                ))

    async def expire_topup(self, topup_id: str) -> None:
        await self.pool.execute(
            "UPDATE topups SET status = 'expired' WHERE id = $1 AND status = 'pending'",
            topup_id,
        )
