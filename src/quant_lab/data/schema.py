from __future__ import annotations

REQUIRED_PRICE_COLUMNS = [
    "date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "adj_close",
    "volume",
    "amount",
]

OPTIONAL_PRICE_COLUMNS = [
    "sector",
    "industry",
    "market_cap",
    "is_tradable",
    "limit_up",
    "limit_down",
    "suspended",
]
