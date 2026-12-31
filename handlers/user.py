"""Start menu and catalog browsing (read-only shopping)."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from database import Database
from utils import format_price

router = Router(name="user")


def _is_admin(user_id: int, config: Config) -> bool:
    return user_id in config.admin_ids


WELCOME = (
    "👋 Bienvenue dans la boutique !\n\n"
    "Parcourez le catalogue, ajoutez des articles au panier, puis passez commande."
)


def _menu_markup(user_id: int, config: Config):
    url = config.webapp_url if config.webapp_enabled else None
    return kb.main_menu(_is_admin(user_id, config), url)


@router.message(CommandStart())
async def cmd_start(message: Message, config: Config) -> None:
    await message.answer(WELCOME, reply_markup=_menu_markup(message.from_user.id, config))


@router.callback_query(F.data == "menu")
async def show_menu(call: CallbackQuery, config: Config) -> None:
    await call.message.edit_text(WELCOME, reply_markup=_menu_markup(call.from_user.id, config))
    await call.answer()


@router.callback_query(F.data == "catalog")
async def show_catalog(call: CallbackQuery, db: Database) -> None:
    categories = await db.list_categories()
    if not categories:
        await call.answer("La boutique est vide pour le moment.", show_alert=True)
        return
    await call.message.edit_text(
        "🛍 Choisissez une catégorie :", reply_markup=kb.categories_menu(categories)
    )
    await call.answer()


@router.callback_query(F.data.startswith("cat:"))
async def show_category(call: CallbackQuery, db: Database, config: Config) -> None:
    category_id = int(call.data.split(":", 1)[1])
    category = await db.get_category(category_id)
    if category is None:
        await call.answer("Catégorie introuvable.", show_alert=True)
        return
    products = await db.list_products(category_id)
    if not products:
        await call.answer("Aucun produit dans cette catégorie.", show_alert=True)
        return
    await call.message.edit_text(
        f"📦 {category.name}", reply_markup=kb.products_menu(products, config.currency)
    )
    await call.answer()


@router.callback_query(F.data.startswith("prod:"))
async def show_product(call: CallbackQuery, db: Database, config: Config) -> None:
    product_id = int(call.data.split(":", 1)[1])
    product = await db.get_product(product_id)
    if product is None or not product.is_active:
        await call.answer("Produit indisponible.", show_alert=True)
        return

    stock_line = ""
    if product.stock == 0:
        stock_line = "\n\n⚠️ Rupture de stock."
    elif product.stock > 0:
        stock_line = f"\n\nStock : {product.stock}"

    caption = (
        f"<b>{product.name}</b>\n\n"
        f"{product.description}\n\n"
        f"💶 {format_price(product.price, config.currency)}{stock_line}"
    )
    markup = kb.product_card(product)

    # Replace the previous message with photo card when a photo exists.
    if product.photo_id:
        await call.message.delete()
        await call.message.answer_photo(
            product.photo_id, caption=caption, reply_markup=markup
        )
    else:
        await call.message.edit_text(caption, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data == "noop")
async def noop(call: CallbackQuery) -> None:
    await call.answer()
