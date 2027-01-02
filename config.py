"""Runtime configuration loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _parse_admin_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            ids.add(int(part))
    return ids


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: set[int]
    payment_provider_token: str
    currency: str
    database_url: str
    webapp_url: str
    paypal_client_id: str
    paypal_secret: str
    crypto_addresses: dict  # method -> address, e.g. {"btc": "bc1..."}
    crypto_confirms: dict   # method -> required confirmations
    crypto_poll_seconds: int
    ethplorer_key: str

    @property
    def payments_enabled(self) -> bool:
        return bool(self.payment_provider_token)

    @property
    def webapp_enabled(self) -> bool:
        return self.webapp_url.startswith("https://")

    @property
    def paypal_enabled(self) -> bool:
        return bool(self.paypal_client_id and self.paypal_secret)

    def crypto_address(self, method: str) -> str | None:
        return self.crypto_addresses.get(method) or None


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is not set. Copy .env.example to .env and fill it in.")
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set (PostgreSQL connection string).")
    return Config(
        bot_token=token,
        admin_ids=_parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        payment_provider_token=os.getenv("PAYMENT_PROVIDER_TOKEN", "").strip(),
        currency=os.getenv("CURRENCY", "EUR").strip().upper(),
        database_url=dsn,
        webapp_url=os.getenv("WEBAPP_URL", "").strip(),
        paypal_client_id=os.getenv("PAYPAL_CLIENT_ID", "").strip(),
        paypal_secret=os.getenv("PAYPAL_SECRET", "").strip(),
        crypto_addresses={
            m: os.getenv(f"CRYPTO_ADDR_{m.upper()}", "").strip()
            for m in ("btc", "eth", "ltc", "sol")
        },
        crypto_confirms={
            "btc": int(os.getenv("CRYPTO_CONFIRMS_BTC", "1")),
            "eth": int(os.getenv("CRYPTO_CONFIRMS_ETH", "12")),
        },
        crypto_poll_seconds=int(os.getenv("CRYPTO_POLL_SECONDS", "60")),
        ethplorer_key=os.getenv("ETHPLORER_KEY", "freekey").strip(),
    )
