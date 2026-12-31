"""Admin panel: manage categories, products and orders (FSM-driven)."""
from __future__ import annotations

import time

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import Config
from database import Database
from utils import format_price, parse_price

router = Router(name="admin")


class AddCategory(StatesGroup):
    name = State()


class AddProduct(StatesGroup):
    category = State()
    name = State()
    description = State()
    price = State()
    stock = State()
    photo = State()


def _is_admin(user_id: int, config: Config) -> bool:
    return user_id in config.admin_ids


def _admin_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Ajouter une catégorie", callback_data="a_addcat")
    kb.button(text="➕ Ajouter un produit", callback_data="a_addprod")
    kb.button(text="🗂 Gérer les produits", callback_data="a_prods")
    kb.button(text="🗑 Supprimer une catégorie", callback_data="a_delcat")
    kb.button(text="📜 Dernières commandes", callback_data="a_orders")
    kb.button(text="⬅️ Menu", callback_data="menu")
    kb.adjust(1)
    return kb.as_markup()


@router.callback_query(F.data == "admin")
async def admin_menu(call: CallbackQuery, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    await call.message.edit_text("⚙️ <b>Panneau admin</b>", reply_markup=_admin_menu())
    await call.answer()


@router.message(Command("admin"))
async def admin_cmd(message: Message, config: Config) -> None:
    if not _is_admin(message.from_user.id, config):
        return
    await message.answer("⚙️ <b>Panneau admin</b>", reply_markup=_admin_menu())


# ---- add category ------------------------------------------------------
@router.callback_query(F.data == "a_addcat")
async def add_cat_start(call: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    await state.set_state(AddCategory.name)
    await call.message.answer("Nom de la nouvelle catégorie ? (/cancel pour annuler)")
    await call.answer()


@router.message(AddCategory.name)
async def add_cat_name(message: Message, state: FSMContext, db: Database) -> None:
    await db.add_category(message.text.strip())
    await state.clear()
    await message.answer(f"✅ Catégorie « {message.text.strip()} » créée.")


# ---- add product -------------------------------------------------------
@router.callback_query(F.data == "a_addprod")
async def add_prod_start(call: CallbackQuery, state: FSMContext, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    categories = await db.list_categories()
    if not categories:
        await call.answer("Créez d'abord une catégorie.", show_alert=True)
        return
    kb = InlineKeyboardBuilder()
    for cat in categories:
        kb.button(text=cat.name, callback_data=f"a_pc:{cat.id}")
    kb.adjust(1)
    await state.set_state(AddProduct.category)
    await call.message.answer("Dans quelle catégorie ?", reply_markup=kb.as_markup())
    await call.answer()


@router.callback_query(AddProduct.category, F.data.startswith("a_pc:"))
async def add_prod_category(call: CallbackQuery, state: FSMContext) -> None:
    category_id = int(call.data.split(":", 1)[1])
    await state.update_data(category_id=category_id)
    await state.set_state(AddProduct.name)
    await call.message.answer("Nom du produit ? (/cancel pour annuler)")
    await call.answer()


@router.message(AddProduct.name)
async def add_prod_name(message: Message, state: FSMContext) -> None:
    await state.update_data(name=message.text.strip())
    await state.set_state(AddProduct.description)
    await message.answer("Description ? (envoyez « - » pour aucune)")


@router.message(AddProduct.description)
async def add_prod_desc(message: Message, state: FSMContext) -> None:
    desc = message.text.strip()
    await state.update_data(description="" if desc == "-" else desc)
    await state.set_state(AddProduct.price)
    await message.answer("Prix ? (ex: 12.99)")


@router.message(AddProduct.price)
async def add_prod_price(message: Message, state: FSMContext) -> None:
    try:
        price = parse_price(message.text)
    except ValueError:
        await message.answer("Prix invalide. Réessayez (ex: 12.99).")
        return
    await state.update_data(price=price)
    await state.set_state(AddProduct.stock)
    await message.answer("Stock ? (nombre, ou « - » pour illimité)")


@router.message(AddProduct.stock)
async def add_prod_stock(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    if raw == "-":
        stock = -1
    else:
        try:
            stock = int(raw)
            if stock < 0:
                raise ValueError
        except ValueError:
            await message.answer("Stock invalide. Entrez un entier ≥ 0, ou « - ».")
            return
    await state.update_data(stock=stock)
    await state.set_state(AddProduct.photo)
    await message.answer("Envoyez une photo du produit, ou « - » pour aucune.")


@router.message(AddProduct.photo, F.photo)
async def add_prod_photo(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    photo_id = message.photo[-1].file_id
    await _finish_product(message, state, db, config, photo_id)


@router.message(AddProduct.photo)
async def add_prod_nophoto(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    if message.text and message.text.strip() == "-":
        await _finish_product(message, state, db, config, None)
    else:
        await message.answer("Envoyez une photo, ou « - » pour aucune.")


async def _finish_product(
    message: Message, state: FSMContext, db: Database, config: Config, photo_id: str | None
) -> None:
    data = await state.get_data()
    await db.add_product(
        category_id=data["category_id"],
        name=data["name"],
        description=data["description"],
        price=data["price"],
        stock=data["stock"],
        photo_id=photo_id,
    )
    await state.clear()
    await message.answer(
        f"✅ Produit « {data['name']} » ajouté "
        f"({format_price(data['price'], config.currency)})."
    )


# ---- manage / delete ---------------------------------------------------
@router.callback_query(F.data == "a_prods")
async def manage_products(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    categories = await db.list_categories()
    kb = InlineKeyboardBuilder()
    count = 0
    for cat in categories:
        for p in await db.list_products(cat.id, only_active=False):
            count += 1
            flag = "✅" if p.is_active else "🚫"
            kb.button(text=f"{flag} {p.name}", callback_data=f"a_tgl:{p.id}")
            kb.button(text="🗑", callback_data=f"a_delp:{p.id}")
    if count == 0:
        await call.answer("Aucun produit.", show_alert=True)
        return
    kb.button(text="⬅️ Admin", callback_data="admin")
    # Two columns per product row (toggle + delete), back button on its own row.
    kb.adjust(*([2] * count), 1)
    await call.message.edit_text(
        "🗂 Produits (✅ actif / 🚫 masqué). Touchez pour basculer, 🗑 pour supprimer.",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("a_tgl:"))
async def toggle_product(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    product_id = int(call.data.split(":", 1)[1])
    product = await db.get_product(product_id)
    if product:
        await db.set_product_active(product_id, not product.is_active)
    await manage_products(call, db, config)


@router.callback_query(F.data.startswith("a_delp:"))
async def delete_product(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    product_id = int(call.data.split(":", 1)[1])
    await db.delete_product(product_id)
    await call.answer("Produit supprimé.")
    await manage_products(call, db, config)


@router.callback_query(F.data == "a_delcat")
async def delete_category_menu(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    categories = await db.list_categories()
    if not categories:
        await call.answer("Aucune catégorie.", show_alert=True)
        return
    kb = InlineKeyboardBuilder()
    for cat in categories:
        kb.button(text=f"🗑 {cat.name}", callback_data=f"a_dc:{cat.id}")
    kb.button(text="⬅️ Admin", callback_data="admin")
    kb.adjust(1)
    await call.message.edit_text(
        "⚠️ Supprimer une catégorie supprime aussi ses produits.",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("a_dc:"))
async def delete_category(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    category_id = int(call.data.split(":", 1)[1])
    await db.delete_category(category_id)
    await call.answer("Catégorie supprimée.")
    await delete_category_menu(call, db, config)


@router.callback_query(F.data == "a_orders")
async def recent_orders(call: CallbackQuery, db: Database, config: Config) -> None:
    if not _is_admin(call.from_user.id, config):
        await call.answer("Accès refusé.", show_alert=True)
        return
    orders = await db.list_recent_orders(20)
    if not orders:
        await call.answer("Aucune commande.", show_alert=True)
        return
    rows = []
    for o in orders:
        when = time.strftime("%d/%m %H:%M", time.localtime(o["created_at"]))
        user = f"@{o['username']}" if o["username"] else f"id {o['user_id']}"
        rows.append(
            f"#{o['id']} • {when} • {user} • "
            f"{format_price(int(o['total']), config.currency)} • {o['status']}"
        )
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Admin", callback_data="admin")
    await call.message.edit_text(
        "📜 <b>Dernières commandes</b>\n\n" + "\n".join(rows),
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    if await state.get_state() is not None:
        await state.clear()
        await message.answer("Annulé.")
