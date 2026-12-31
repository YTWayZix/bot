"""SQLite data access layer. Prices are stored as integer minor units (cents)."""
from __future__ import annotations

import time
from dataclasses import dataclass

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price       INTEGER NOT NULL,          -- minor units (cents)
    stock       INTEGER NOT NULL DEFAULT -1, -- -1 = unlimited
    photo_id    TEXT,                       -- Telegram file_id, optional
    is_active   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cart_items (
    user_id     INTEGER NOT NULL,
    product_id  INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    quantity    INTEGER NOT NULL,
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    username    TEXT,
    total       INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id    INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id  INTEGER,
    name        TEXT NOT NULL,
    price       INTEGER NOT NULL,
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
    def __init__(self, path: str) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._conn

    # ---- categories ----------------------------------------------------
    async def list_categories(self) -> list[Category]:
        rows = await self.conn.execute_fetchall(
            "SELECT id, name, position FROM categories ORDER BY position, name"
        )
        return [Category(**dict(r)) for r in rows]

    async def get_category(self, category_id: int) -> Category | None:
        async with self.conn.execute(
            "SELECT id, name, position FROM categories WHERE id = ?", (category_id,)
        ) as cur:
            row = await cur.fetchone()
        return Category(**dict(row)) if row else None

    async def add_category(self, name: str, position: int = 0) -> int:
        cur = await self.conn.execute(
            "INSERT INTO categories (name, position) VALUES (?, ?)", (name, position)
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def delete_category(self, category_id: int) -> None:
        await self.conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        await self.conn.commit()

    # ---- products ------------------------------------------------------
    async def list_products(self, category_id: int, only_active: bool = True) -> list[Product]:
        query = "SELECT * FROM products WHERE category_id = ?"
        params: tuple = (category_id,)
        if only_active:
            query += " AND is_active = 1"
        query += " ORDER BY name"
        rows = await self.conn.execute_fetchall(query, params)
        return [Product(**dict(r)) for r in rows]

    async def get_product(self, product_id: int) -> Product | None:
        async with self.conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ) as cur:
            row = await cur.fetchone()
        return Product(**dict(row)) if row else None

    async def add_product(
        self,
        category_id: int,
        name: str,
        description: str,
        price: int,
        stock: int = -1,
        photo_id: str | None = None,
    ) -> int:
        cur = await self.conn.execute(
            "INSERT INTO products (category_id, name, description, price, stock, photo_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (category_id, name, description, price, stock, photo_id),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def set_product_active(self, product_id: int, active: bool) -> None:
        await self.conn.execute(
            "UPDATE products SET is_active = ? WHERE id = ?", (1 if active else 0, product_id)
        )
        await self.conn.commit()

    async def delete_product(self, product_id: int) -> None:
        await self.conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        await self.conn.commit()

    async def decrement_stock(self, product_id: int, qty: int) -> None:
        # Only touch limited-stock products (stock >= 0); clamp at 0.
        await self.conn.execute(
            "UPDATE products SET stock = MAX(stock - ?, 0) WHERE id = ? AND stock >= 0",
            (qty, product_id),
        )
        await self.conn.commit()

    # ---- cart ----------------------------------------------------------
    async def add_to_cart(self, user_id: int, product_id: int, qty: int = 1) -> None:
        await self.conn.execute(
            "INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, product_id) DO UPDATE SET quantity = quantity + excluded.quantity",
            (user_id, product_id, qty),
        )
        await self.conn.commit()

    async def set_cart_quantity(self, user_id: int, product_id: int, qty: int) -> None:
        if qty <= 0:
            await self.remove_from_cart(user_id, product_id)
            return
        await self.conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND product_id = ?",
            (qty, user_id, product_id),
        )
        await self.conn.commit()

    async def remove_from_cart(self, user_id: int, product_id: int) -> None:
        await self.conn.execute(
            "DELETE FROM cart_items WHERE user_id = ? AND product_id = ?", (user_id, product_id)
        )
        await self.conn.commit()

    async def clear_cart(self, user_id: int) -> None:
        await self.conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
        await self.conn.commit()

    async def get_cart(self, user_id: int) -> list[CartLine]:
        rows = await self.conn.execute_fetchall(
            "SELECT c.product_id, p.name, p.price, c.quantity "
            "FROM cart_items c JOIN products p ON p.id = c.product_id "
            "WHERE c.user_id = ? AND p.is_active = 1 ORDER BY p.name",
            (user_id,),
        )
        return [CartLine(r["product_id"], r["name"], r["price"], r["quantity"]) for r in rows]

    # ---- orders --------------------------------------------------------
    async def create_order(
        self, user_id: int, username: str | None, lines: list[CartLine]
    ) -> int:
        total = sum(line.subtotal for line in lines)
        cur = await self.conn.execute(
            "INSERT INTO orders (user_id, username, total, status, created_at) "
            "VALUES (?, ?, ?, 'pending', ?)",
            (user_id, username, total, int(time.time())),
        )
        order_id = int(cur.lastrowid)
        await self.conn.executemany(
            "INSERT INTO order_items (order_id, product_id, name, price, quantity) "
            "VALUES (?, ?, ?, ?, ?)",
            [(order_id, ln.product_id, ln.name, ln.price, ln.quantity) for ln in lines],
        )
        await self.conn.commit()
        return order_id

    async def set_order_status(self, order_id: int, status: str) -> None:
        await self.conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?", (status, order_id)
        )
        await self.conn.commit()

    async def get_order(self, order_id: int) -> aiosqlite.Row | None:
        async with self.conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ) as cur:
            return await cur.fetchone()

    async def list_recent_orders(self, limit: int = 20) -> list[aiosqlite.Row]:
        return await self.conn.execute_fetchall(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
        )
