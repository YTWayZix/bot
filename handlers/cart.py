"""Cart management, checkout and payment."""
from __future__ import annotations

import json

from aiogram import Bot, F, Router
from aiogram.types import (
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

import keyboards as kb
from config import Config
from database import CartLine, Database
from utils import format_price

router = Router(name="cart")


def _render_cart(lines, currency: str) -> str:
    if not lines:
        return "🧺 Votre panier est vide."
    rows = [
        f"• {ln.name} ×{ln.quantity} — {format_price(ln.subtotal, currency)}"
        for ln in lines
    ]
    total = sum(ln.subtotal for ln in lines)
    rows.append(f"\n<b>Total : {format_price(total, currency)}</b>")
    return "🧺 <b>Votre panier</b>\n\n" + "\n".join(rows)


async def _show_cart(message: Message, user_id: int, db: Database, config: Config) -> None:
    lines = await db.get_cart(user_id)
    text = _render_cart(lines, config.currency)
    markup = kb.cart_menu(lines, config.payments_enabled)
    # The message may be a photo card (no editable text); fall back to a new message.
    if message.text is not None:
        await message.edit_text(text, reply_markup=markup)
    else:
        await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("add:"))
async def add_to_cart(call: CallbackQuery, db: Database) -> None:
    product_id = int(call.data.split(":", 1)[1])
    product = await db.get_product(product_id)
    if product is None or not product.is_active:
        await call.answer("Produit indisponible.", show_alert=True)
        return
    if product.stock == 0:
        await call.answer("Rupture de stock.", show_alert=True)
        return
    await db.add_to_cart(call.from_user.id, product_id, 1)
    await call.answer("Ajouté au panier ✅")


@router.callback_query(F.data == "cart")
async def view_cart(call: CallbackQuery, db: Database, config: Config) -> None:
    await _show_cart(call.message, call.from_user.id, db, config)
    await call.answer()


@router.callback_query(F.data.startswith("inc:"))
async def inc_item(call: CallbackQuery, db: Database, config: Config) -> None:
    product_id = int(call.data.split(":", 1)[1])
    await db.add_to_cart(call.from_user.id, product_id, 1)
    await _show_cart(call.message, call.from_user.id, db, config)
    await call.answer()


@router.callback_query(F.data.startswith("dec:"))
async def dec_item(call: CallbackQuery, db: Database, config: Config) -> None:
    product_id = int(call.data.split(":", 1)[1])
    lines = {ln.product_id: ln for ln in await db.get_cart(call.from_user.id)}
    current = lines.get(product_id)
    if current:
        await db.set_cart_quantity(call.from_user.id, product_id, current.quantity - 1)
    await _show_cart(call.message, call.from_user.id, db, config)
    await call.answer()


@router.callback_query(F.data == "clear_cart")
async def clear_cart(call: CallbackQuery, db: Database, config: Config) -> None:
    await db.clear_cart(call.from_user.id)
    await _show_cart(call.message, call.from_user.id, db, config)
    await call.answer("Panier vidé")


@router.callback_query(F.data == "checkout")
async def checkout(call: CallbackQuery, db: Database, config: Config) -> None:
    lines = await db.get_cart(call.from_user.id)
    if not lines:
        await call.answer("Votre panier est vide.", show_alert=True)
        return
    order_id = await db.create_order(
        call.from_user.id, call.from_user.username, lines
    )
    total = sum(ln.subtotal for ln in lines)
    text = (
        f"🧾 <b>Commande #{order_id}</b>\n\n"
        + "\n".join(
            f"• {ln.name} ×{ln.quantity} — {format_price(ln.subtotal, config.currency)}"
            for ln in lines
        )
        + f"\n\n<b>Total : {format_price(total, config.currency)}</b>\n\n"
        "Choisissez un mode de paiement :"
    )
    markup = kb.pay_menu(order_id, config.payments_enabled)
    if call.message.text is not None:
        await call.message.edit_text(text, reply_markup=markup)
    else:
        await call.message.answer(text, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data.startswith("pay:"))
async def pay_card(call: CallbackQuery, db: Database, config: Config, bot: Bot) -> None:
    if not config.payments_enabled:
        await call.answer("Paiement par carte indisponible.", show_alert=True)
        return
    order_id = int(call.data.split(":", 1)[1])
    order = await db.get_order(order_id)
    if order is None or order["user_id"] != call.from_user.id:
        await call.answer("Commande introuvable.", show_alert=True)
        return
    if order["status"] != "pending":
        await call.answer("Cette commande est déjà traitée.", show_alert=True)
        return
    prices = [LabeledPrice(label=f"Commande #{order_id}", amount=int(order["total"]))]
    await bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"Commande #{order_id}",
        description="Paiement de votre commande en boutique.",
        payload=f"order:{order_id}",
        provider_token=config.payment_provider_token,
        currency=config.currency,
        prices=prices,
    )
    await call.answer()


@router.callback_query(F.data.startswith("manual:"))
async def pay_manual(call: CallbackQuery, db: Database, config: Config, bot: Bot) -> None:
    order_id = int(call.data.split(":", 1)[1])
    order = await db.get_order(order_id)
    if order is None or order["user_id"] != call.from_user.id:
        await call.answer("Commande introuvable.", show_alert=True)
        return
    await call.message.answer(
        f"📩 Commande #{order_id} enregistrée.\n"
        "Un administrateur va vous contacter pour finaliser le paiement et la livraison."
    )
    username = f"@{call.from_user.username}" if call.from_user.username else "(sans pseudo)"
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"🔔 Nouvelle commande manuelle #{order_id}\n"
                f"Client : {username} (id {call.from_user.id})\n"
                f"Total : {format_price(int(order['total']), config.currency)}",
            )
        except Exception:
            # An admin who never started the bot cannot be messaged; skip quietly.
            pass
    await call.answer()


@router.message(F.web_app_data)
async def on_webapp_order(message: Message, db: Database, config: Config, bot: Bot) -> None:
    """Order submitted from the Telegram Mini App (webapp/)."""
    try:
        payload = json.loads(message.web_app_data.data)
    except (json.JSONDecodeError, TypeError):
        await message.answer("Commande illisible. Réessayez depuis la boutique.")
        return
    if payload.get("type") != "order" or not payload.get("items"):
        await message.answer("Commande vide ou invalide.")
        return

    # NOTE: the Mini App catalog is client-side; for production, re-price each
    # item server-side against a trusted source before creating the order.
    lines: list[CartLine] = []
    for item in payload["items"]:
        try:
            lines.append(
                CartLine(
                    product_id=0,
                    name=str(item["name"])[:120],
                    price=int(item["price"]),
                    quantity=max(1, int(item["qty"])),
                )
            )
        except (KeyError, ValueError, TypeError):
            continue
    if not lines:
        await message.answer("Aucun article valide dans la commande.")
        return

    order_id = await db.create_order(message.from_user.id, message.from_user.username, lines)
    total = sum(ln.subtotal for ln in lines)
    summary = "\n".join(
        f"• {ln.name} ×{ln.quantity} — {format_price(ln.subtotal, config.currency)}"
        for ln in lines
    )

    # Payments on: send a card invoice straight away (auto-confirmed by
    # the successful_payment handler). Otherwise fall back to manual follow-up.
    if config.payments_enabled:
        await message.answer(
            f"🧾 <b>Commande #{order_id}</b>\n\n{summary}\n\n"
            f"<b>Total : {format_price(total, config.currency)}</b>"
        )
        await bot.send_invoice(
            chat_id=message.from_user.id,
            title=f"Commande #{order_id}",
            description="Paiement de votre commande en boutique.",
            payload=f"order:{order_id}",
            provider_token=config.payment_provider_token,
            currency=config.currency,
            prices=[LabeledPrice(label=f"Commande #{order_id}", amount=total)],
        )
        return

    await message.answer(
        f"🧾 <b>Commande #{order_id}</b>\n\n{summary}\n\n"
        f"<b>Total : {format_price(total, config.currency)}</b>\n\n"
        "Un administrateur va vous contacter pour le paiement et la livraison.",
    )
    username = f"@{message.from_user.username}" if message.from_user.username else "(sans pseudo)"
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"🔔 Commande Mini App #{order_id}\n"
                f"Client : {username} (id {message.from_user.id})\n"
                f"Total : {format_price(total, config.currency)}",
            )
        except Exception:
            pass


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, bot: Bot) -> None:
    # Approve all pre-checkouts; real stock/price checks happened at order creation.
    await bot.answer_pre_checkout_query(query.id, ok=True)


@router.message(F.successful_payment)
async def on_paid(message: Message, db: Database, config: Config, bot: Bot) -> None:
    payload = message.successful_payment.invoice_payload

    # Wallet top-up paid by card: credit the balance. Payload: topup:<uid>:<amount>
    if payload.startswith("topup:"):
        try:
            _, uid_s, amount_s = payload.split(":", 2)
            uid, amount = int(uid_s), int(amount_s)
        except (ValueError, IndexError):
            return
        if uid != message.from_user.id or amount <= 0:
            return
        charge_id = message.successful_payment.telegram_payment_charge_id
        balance = await db.credit_wallet(uid, amount, "topup", f"card:{charge_id}")
        await message.answer(
            f"✅ Solde crédité de {format_price(amount, config.currency)}.\n"
            f"Nouveau solde : {format_price(balance, config.currency)}"
        )
        return

    if not payload.startswith("order:"):
        return
    order_id = int(payload.split(":", 1)[1])
    order = await db.get_order(order_id)
    if order is None:
        return
    await db.set_order_status(order_id, "paid")
    # Decrement stock for each ordered line.
    for item in await db.order_items(order_id):
        if item["product_id"]:
            await db.decrement_stock(item["product_id"], item["quantity"])
    await db.clear_cart(message.from_user.id)
    await message.answer(
        f"✅ Paiement reçu pour la commande #{order_id}. Merci pour votre achat !"
    )
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"💰 Commande #{order_id} payée "
                f"({format_price(int(order['total']), config.currency)}).",
            )
        except Exception:
            pass
