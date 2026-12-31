"""Inline keyboard builders."""
from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import CartLine, Category, Product
from utils import format_price


def main_menu(is_admin: bool, webapp_url: str | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if webapp_url:
        kb.button(text="🚀 Ouvrir la boutique", web_app=WebAppInfo(url=webapp_url))
    kb.button(text="🛍 Catalogue (chat)", callback_data="catalog")
    kb.button(text="🧺 Mon panier", callback_data="cart")
    if is_admin:
        kb.button(text="⚙️ Admin", callback_data="admin")
    kb.adjust(1)
    return kb.as_markup()


def categories_menu(categories: list[Category]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for cat in categories:
        kb.button(text=cat.name, callback_data=f"cat:{cat.id}")
    kb.button(text="⬅️ Menu", callback_data="menu")
    kb.adjust(1)
    return kb.as_markup()


def products_menu(products: list[Product], currency: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for p in products:
        kb.button(
            text=f"{p.name} — {format_price(p.price, currency)}",
            callback_data=f"prod:{p.id}",
        )
    kb.button(text="⬅️ Catégories", callback_data="catalog")
    kb.adjust(1)
    return kb.as_markup()


def product_card(product: Product) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Ajouter au panier", callback_data=f"add:{product.id}")
    kb.button(text="🧺 Voir le panier", callback_data="cart")
    kb.button(text="⬅️ Retour", callback_data=f"cat:{product.category_id}")
    kb.adjust(1)
    return kb.as_markup()


def cart_menu(lines: list[CartLine], payments_enabled: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for ln in lines:
        kb.button(text=f"➖ {ln.name}", callback_data=f"dec:{ln.product_id}")
        kb.button(text=f"{ln.quantity}", callback_data="noop")
        kb.button(text="➕", callback_data=f"inc:{ln.product_id}")
    if lines:
        kb.button(text="✅ Commander", callback_data="checkout")
        kb.button(text="🗑 Vider le panier", callback_data="clear_cart")
    kb.button(text="⬅️ Menu", callback_data="menu")
    # 3 columns per product row, then 1-column action rows.
    layout = [3] * len(lines)
    if lines:
        layout += [1, 1]
    layout += [1]
    kb.adjust(*layout)
    return kb.as_markup()


def pay_menu(order_id: int, payments_enabled: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if payments_enabled:
        kb.button(text="💳 Payer par carte", callback_data=f"pay:{order_id}")
    kb.button(text="📩 Paiement manuel / contact", callback_data=f"manual:{order_id}")
    kb.button(text="⬅️ Menu", callback_data="menu")
    kb.adjust(1)
    return kb.as_markup()
