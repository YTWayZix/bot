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
