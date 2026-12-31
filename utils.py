"""Small shared helpers."""
from __future__ import annotations


def format_price(minor_units: int, currency: str) -> str:
    """Render integer minor units as a human price, e.g. 1299 -> '12.99 EUR'."""
    return f"{minor_units / 100:.2f} {currency}"


def parse_price(text: str) -> int:
    """Parse a user-typed price ('12.99', '12,99', '12') into integer minor units."""
    cleaned = text.strip().replace(",", ".")
    value = float(cleaned)
    if value < 0:
        raise ValueError("Price cannot be negative.")
    return round(value * 100)
