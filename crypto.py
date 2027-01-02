"""Self-hosted crypto top-up: price feed, amount conversion, on-chain watcher.

Design (low-volume, no third-party processor):
  - One merchant receiving address per coin (watch-only, never a private key).
  - Each top-up gets a UNIQUE expected amount (base + tiny per-intent offset) so
    an incoming payment can be matched to exactly one pending intent.
  - The balance is credited ONLY after >= min_conf on-chain confirmations, once
    (confirm_topup is idempotent).

Supported now: BTC (blockstream.info), ETH (api.ethplorer.io).
LTC/SOL need an explorer choice and are not enabled here.

Amounts:
  - BTC in satoshi (int, 1e8 per BTC): exact integer matching.
  - ETH in wei (int, 1e18 per ETH): exact integer matching via raw tx value.
"""
from __future__ import annotations

import aiohttp

COINS = {
    "btc": {"cg_id": "bitcoin", "decimals": 8, "default_conf": 1},
    "eth": {"cg_id": "ethereum", "decimals": 18, "default_conf": 12},
}

PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"
BLOCKSTREAM = "https://blockstream.info/api"
ETHPLORER = "https://api.ethplorer.io"

# Per-intent uniqueness: add up to this many smallest-units so concurrent
# top-ups of the same coin get distinct expected amounts.
OFFSET_RANGE = {"btc": 9999, "eth": 9_999_999_999}  # sat / wei


async def _get_json(session: aiohttp.ClientSession, url: str, params: dict | None = None):
    async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=20)) as r:
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status} for {url}")
        return await r.json()


async def eur_price(coin: str) -> float:
    """EUR per 1 unit of coin (e.g. EUR per BTC)."""
    cg = COINS[coin]["cg_id"]
    async with aiohttp.ClientSession() as s:
        js = await _get_json(s, PRICE_URL, {"ids": cg, "vs_currencies": "eur"})
    return float(js[cg]["eur"])


def base_amount_smallest(coin: str, eur_minor: int, price_eur: float) -> int:
    """Convert an amount in EUR cents to the coin's smallest unit at a locked rate."""
    decimals = COINS[coin]["decimals"]
    eur = eur_minor / 100.0
    units = eur / price_eur                      # coin units
    return round(units * (10 ** decimals))


def apply_offset(coin: str, base_smallest: int, seq: int) -> int:
    """Add a deterministic per-intent offset so each expected amount is unique."""
    return base_smallest + (seq % OFFSET_RANGE[coin])


def human_amount(coin: str, smallest: int) -> str:
    decimals = COINS[coin]["decimals"]
    return f"{smallest / (10 ** decimals):.{decimals}f}".rstrip("0").rstrip(".")


# ---- on-chain matching -------------------------------------------------
async def find_btc_payment(address: str, expected_sat: int, since_ts: int,
                           min_conf: int) -> str | None:
    """Return the txid that paid exactly expected_sat to address with enough
    confirmations and after since_ts, else None."""
    async with aiohttp.ClientSession() as s:
        tip = int(await _get_json(s, f"{BLOCKSTREAM}/blocks/tip/height"))
        txs = await _get_json(s, f"{BLOCKSTREAM}/address/{address}/txs")
        for tx in txs:
            st = tx.get("status", {})
            if not st.get("confirmed"):
                continue
            block_time = st.get("block_time", 0)
            if block_time and block_time < since_ts - 3600:
                continue  # older than the intent (1h grace)
            conf = tip - int(st.get("block_height", tip)) + 1
            if conf < min_conf:
                continue
            paid = sum(
                v.get("value", 0)
                for v in tx.get("vout", [])
                if v.get("scriptpubkey_address") == address
            )
            if paid == expected_sat:
                return tx.get("txid")
    return None


async def find_eth_payment(address: str, expected_wei: int, since_ts: int,
                           min_conf: int, api_key: str = "freekey") -> str | None:
    """Return the tx hash paying exactly expected_wei to address, confirmed, else None.

    Uses ethplorer getAddressHistory for ETH transfers, then getTxInfo for the
    raw wei value and confirmations (ethplorer 'value' is a rounded float, so it
    is only a candidate filter; the raw value decides the match)."""
    addr = address.lower()
    async with aiohttp.ClientSession() as s:
        hist = await _get_json(s, f"{ETHPLORER}/getAddressHistory/{addr}", {
            "apiKey": api_key, "type": "transfer", "limit": "50",
        })
        for op in hist.get("operations", []):
            if (op.get("to") or "").lower() != addr:
                continue
            if int(op.get("timestamp", 0)) < since_ts - 3600:
                continue
            tx_hash = op.get("transactionHash")
            if not tx_hash:
                continue
            info = await _get_json(s, f"{ETHPLORER}/getTxInfo/{tx_hash}", {"apiKey": api_key})
            if not info.get("success"):
                continue
            if int(info.get("confirmations", 0)) < min_conf:
                continue
            # info['value'] is ETH as a number; convert to wei and compare exactly.
            wei = round(float(info.get("value", 0)) * (10 ** 18))
            if wei == expected_wei:
                return tx_hash
    return None


async def find_payment(coin: str, address: str, expected_smallest: int,
                       since_ts: int, min_conf: int,
                       eth_api_key: str = "freekey") -> str | None:
    if coin == "btc":
        return await find_btc_payment(address, expected_smallest, since_ts, min_conf)
    if coin == "eth":
        return await find_eth_payment(address, expected_smallest, since_ts, min_conf, eth_api_key)
    return None
