"""HTTP API for the Telegram Mini App wallet/shop.

Runs as a SEPARATE Railway web service (not the bot worker). It:
  - serves the Mini App static files (webapp/),
  - authenticates every call with Telegram WebApp initData (HMAC),
  - is the single source of truth for catalog prices and wallet balance,
  - lets a user pay an order from their wallet balance (server-priced),
  - creates top-up intents (card via Telegram invoice link; crypto/PayPal
    are gated behind provider config and credited only on verified proof).

SECURITY: balance is credited ONLY by confirm_topup, which runs from a
verified payment proof (Telegram successful_payment in the bot worker, a
signed PayPal webhook, or an on-chain confirmation). A Mini App call can
never credit a balance by itself.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qsl

import aiohttp
from aiohttp import web

import crypto
from config import load_config
from database import CartLine, Database

log = logging.getLogger("api")

BASE = Path(__file__).resolve().parent
WEBAPP_DIR = BASE / "webapp"
CATALOG_PATH = BASE / "data" / "catalog.json"

MIN_TOPUP = 100        # 1.00 in minor units
MAX_TOPUP = 1_000_000  # 10 000.00 safety cap
TOPUP_TTL = 30 * 60    # crypto/paypal intent lifetime (s)


def load_catalog() -> dict:
    with open(CATALOG_PATH, encoding="utf-8") as f:
        return json.load(f)


def verify_init_data(init_data: str, bot_token: str, max_age: int = 86400) -> dict | None:
    """Validate Telegram WebApp initData. Returns the user dict or None.

    Spec: secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token);
    hash = HMAC_SHA256(key=secret_key, msg=data_check_string). Constant-time compare.
    """
    if not init_data:
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        return None
    data_check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received_hash):
        return None
    # Reject stale initData to limit replay.
    try:
        if max_age and (time.time() - int(pairs.get("auth_date", "0"))) > max_age:
            return None
    except ValueError:
        return None
    try:
        return json.loads(pairs["user"])
    except (KeyError, json.JSONDecodeError):
        return None


def _auth(request: web.Request, body: dict) -> dict | None:
    token = request.app["config"].bot_token
    return verify_init_data(body.get("initData", ""), token)


async def _read_json(request: web.Request) -> dict:
    try:
        return await request.json()
    except Exception:
        return {}


# ---- routes ------------------------------------------------------------
async def catalog_handler(request: web.Request) -> web.Response:
    return web.json_response(request.app["catalog"])


async def me_handler(request: web.Request) -> web.Response:
    body = await _read_json(request)
    user = _auth(request, body)
    if not user:
        return web.json_response({"error": "auth"}, status=401)
    db: Database = request.app["db"]
    uid = int(user["id"])
    balance = await db.get_balance(uid)
    orders = await db.orders_of_user(uid, 20)
    history = await db.wallet_history(uid, 20)
    return web.json_response({
        "currency": request.app["config"].currency,
        "balance": balance,
        "orders": [
            {"id": o["id"], "total": int(o["total"]), "status": o["status"],
             "created_at": int(o["created_at"])}
            for o in orders
        ],
        "history": [
            {"amount": int(h["amount"]), "kind": h["kind"], "ref": h["ref"],
             "created_at": int(h["created_at"])}
            for h in history
        ],
    })


def _price_items(catalog: dict, items: list) -> list[CartLine] | None:
    """Build priced lines from client {id, qty}, using server prices only."""
    by_id = {p["id"]: p for p in catalog["products"]}
    lines: list[CartLine] = []
    for it in items:
        p = by_id.get(str(it.get("id")))
        if not p or not p.get("stock", True):
            continue
        try:
            qty = max(1, int(it.get("qty", 1)))
        except (ValueError, TypeError):
            continue
        lines.append(CartLine(product_id=0, name=p["name"], price=int(p["price"]), quantity=qty))
    return lines or None


async def checkout_handler(request: web.Request) -> web.Response:
    body = await _read_json(request)
    user = _auth(request, body)
    if not user:
        return web.json_response({"error": "auth"}, status=401)
    lines = _price_items(request.app["catalog"], body.get("items", []))
    if not lines:
        return web.json_response({"error": "empty"}, status=400)
    db: Database = request.app["db"]
    uid = int(user["id"])
    total = sum(ln.subtotal for ln in lines)
    ok, balance, order_id = await db.pay_order_from_balance(uid, user.get("username"), lines)
    if not ok:
        return web.json_response({
            "error": "insufficient",
            "balance": balance,
            "total": total,
            "missing": total - balance,
        }, status=402)
    return web.json_response({"ok": True, "order_id": order_id, "balance": balance})


async def topup_handler(request: web.Request) -> web.Response:
    body = await _read_json(request)
    user = _auth(request, body)
    if not user:
        return web.json_response({"error": "auth"}, status=401)
    uid = int(user["id"])
    cfg = request.app["config"]
    try:
        amount = int(body.get("amount", 0))
    except (ValueError, TypeError):
        return web.json_response({"error": "amount"}, status=400)
    if amount < MIN_TOPUP or amount > MAX_TOPUP:
        return web.json_response({"error": "amount_range"}, status=400)
    method = str(body.get("method", "card"))

    if method == "card":
        if not cfg.payments_enabled:
            return web.json_response({"error": "card_unavailable"}, status=503)
        link = await create_invoice_link(
            cfg, title="Recharge du solde",
            description=f"Créditer {amount/100:.2f} {cfg.currency} sur votre solde",
            payload=f"topup:{uid}:{amount}", amount=amount,
        )
        if not link:
            return web.json_response({"error": "invoice_failed"}, status=502)
        return web.json_response({"method": "card", "invoice_link": link})

    if method == "paypal":
        if not cfg.paypal_enabled:
            return web.json_response({"error": "paypal_unconfigured"}, status=503)
        # TODO: create a PayPal order via the REST API and return approve URL.
        return web.json_response({"error": "paypal_unconfigured"}, status=503)

    if method in ("btc", "eth"):
        addr = cfg.crypto_address(method)
        if not addr:
            return web.json_response({"error": "crypto_unconfigured", "coin": method}, status=503)
        db: Database = request.app["db"]
        try:
            price = await crypto.eur_price(method)
        except Exception as e:
            log.warning("price feed failed: %s", e)
            return web.json_response({"error": "price_unavailable"}, status=502)
        base = crypto.base_amount_smallest(method, amount, price)
        if base <= 0:
            return web.json_response({"error": "amount_too_small"}, status=400)
        # Pick a unique expected amount among this coin's pending intents.
        pending = {int(t["pay_amount"]) for t in await db.list_pending_topups(method)}
        expected = base
        for _ in range(50):
            cand = crypto.apply_offset(method, base, secrets.randbelow(crypto.OFFSET_RANGE[method]))
            if cand not in pending:
                expected = cand
                break
        topup_id = uuid.uuid4().hex
        expires = int(time.time()) + TOPUP_TTL
        await db.create_topup(
            topup_id, uid, method, amount, expected, addr,
            crypto.human_amount(method, expected), expires,
        )
        return web.json_response({
            "method": "crypto", "coin": method, "topup_id": topup_id,
            "address": addr, "amount_crypto": crypto.human_amount(method, expected),
            "decimals": crypto.COINS[method]["decimals"],
            "confirmations_required": cfg.crypto_confirms.get(method),
            "expires_at": expires,
        })

    if method in ("ltc", "sol"):
        return web.json_response({"error": "coin_unavailable", "coin": method}, status=503)

    return web.json_response({"error": "method"}, status=400)


async def topup_status_handler(request: web.Request) -> web.Response:
    body = await _read_json(request)
    user = _auth(request, body)
    if not user:
        return web.json_response({"error": "auth"}, status=401)
    db: Database = request.app["db"]
    row = await db.get_topup(str(body.get("topup_id", "")))
    if row is None or int(row["user_id"]) != int(user["id"]):
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response({
        "status": row["status"],
        "balance": await db.get_balance(int(user["id"])),
    })


async def create_invoice_link(cfg, title: str, description: str,
                              payload: str, amount: int) -> str | None:
    """Call Bot API createInvoiceLink (works in production; not in this sandbox)."""
    url = f"https://api.telegram.org/bot{cfg.bot_token}/createInvoiceLink"
    data = {
        "title": title,
        "description": description,
        "payload": payload,
        "provider_token": cfg.payment_provider_token,
        "currency": cfg.currency,
        "prices": json.dumps([{"label": title, "amount": amount}]),
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(url, data=data, timeout=aiohttp.ClientTimeout(total=15)) as r:
            js = await r.json()
            return js.get("result") if js.get("ok") else None


async def paypal_webhook(request: web.Request) -> web.Response:
    # TODO: verify PayPal webhook signature, map to a topup id, confirm_topup.
    return web.json_response({"error": "unconfigured"}, status=503)


async def crypto_watcher(app: web.Application) -> None:
    """Poll pending crypto top-ups and credit them once confirmed on-chain.

    Credits ONLY via confirm_topup (idempotent), from a verified on-chain match.
    """
    cfg = app["config"]
    db: Database = app["db"]
    interval = max(20, cfg.crypto_poll_seconds)
    await asyncio.sleep(5)
    while True:
        try:
            for coin in ("btc", "eth"):
                if not cfg.crypto_address(coin):
                    continue
                min_conf = cfg.crypto_confirms.get(coin, 1)
                for t in await db.list_pending_topups(coin):
                    now = int(time.time())
                    if t["expires_at"] and now > int(t["expires_at"]):
                        await db.expire_topup(t["id"])
                        continue
                    try:
                        txid = await crypto.find_payment(
                            coin, t["address"], int(t["pay_amount"]),
                            int(t["created_at"]), min_conf, cfg.ethplorer_key,
                        )
                    except Exception as e:
                        log.warning("watch %s %s: %s", coin, t["id"], e)
                        continue
                    if txid:
                        bal = await db.confirm_topup(t["id"], txid)
                        log.info("topup %s confirmed tx=%s balance=%s", t["id"], txid, bal)
        except Exception as e:  # keep the loop alive
            log.warning("watcher loop error: %s", e)
        await asyncio.sleep(interval)


async def index_handler(request: web.Request) -> web.Response:
    return web.FileResponse(WEBAPP_DIR / "index.html")


def build_app() -> web.Application:
    config = load_config()
    db = Database(config.database_url)
    app = web.Application()
    app["config"] = config
    app["db"] = db
    app["catalog"] = load_catalog()

    async def on_start(a: web.Application) -> None:
        await a["db"].connect()
        a["watcher"] = asyncio.create_task(crypto_watcher(a))

    async def on_clean(a: web.Application) -> None:
        task = a.get("watcher")
        if task:
            task.cancel()
        await a["db"].close()

    app.on_startup.append(on_start)
    app.on_cleanup.append(on_clean)

    app.router.add_get("/api/catalog", catalog_handler)
    app.router.add_post("/api/me", me_handler)
    app.router.add_post("/api/checkout", checkout_handler)
    app.router.add_post("/api/topup", topup_handler)
    app.router.add_post("/api/topup/status", topup_status_handler)
    app.router.add_post("/api/webhook/paypal", paypal_webhook)
    app.router.add_get("/", index_handler)
    app.router.add_static("/", WEBAPP_DIR, show_index=False)
    return app


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    web.run_app(build_app(), host="0.0.0.0", port=port)
