from __future__ import annotations

import numpy as np
import pandas as pd

from quant_lab.data.validation import validate_price_panel


def make_price_panel(
    symbols: list[str] | None = None,
    periods: int = 180,
    seed: int = 42,
    start_price: float = 100.0,
    base_drift: float = 0.0002,
    volatility: float = 0.018,
    missing_rate: float = 0.0,
    sector_map: dict[str, str] | None = None,
    start_date: str | pd.Timestamp | None = None,
    end_date: str | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Create a deterministic OHLCV-style panel for smoke tests.

    The generated data is not intended to resemble a tradable market. It exists
    only to verify indexing, shifting, factor calculation, and backtest plumbing.
    It must not be interpreted as an investment result.
    """

    if symbols is None:
        symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    if periods <= 0:
        raise ValueError("periods must be positive")
    if start_price <= 0:
        raise ValueError("start_price must be positive")
    if volatility <= 0:
        raise ValueError("volatility must be positive")
    if not 0 <= missing_rate < 1:
        raise ValueError("missing_rate must be in [0, 1)")

    rng = np.random.default_rng(seed)
    if start_date is not None and end_date is not None:
        dates = pd.bdate_range(start=pd.Timestamp(start_date), end=pd.Timestamp(end_date))
        if len(dates) > periods:
            dates = dates[:periods]
    elif start_date is not None:
        dates = pd.bdate_range(start=pd.Timestamp(start_date), periods=periods)
    else:
        end = pd.Timestamp(end_date).normalize() if end_date is not None else pd.Timestamp.today().normalize()
        dates = pd.bdate_range(end=end, periods=periods)
    rows: list[dict[str, object]] = []

    for i, symbol in enumerate(symbols):
        n_dates = len(dates)
        drift = base_drift + i * 0.00003
        shocks = rng.normal(loc=drift, scale=volatility, size=n_dates)
        close = start_price * np.cumprod(1 + shocks)
        open_ = close * (1 + rng.normal(0, 0.003, size=n_dates))
        high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.012, size=n_dates))
        low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.012, size=n_dates))
        volume = rng.integers(500_000, 3_000_000, size=n_dates)

        for date, o, h, l, c, v in zip(dates, open_, high, low, close, volume):
            if missing_rate > 0 and rng.random() < missing_rate:
                continue
            row = {
                "date": date,
                "symbol": symbol,
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "adj_close": float(c),
                "volume": int(v),
                "amount": float(c * v),
            }
            if sector_map is not None:
                row["sector"] = sector_map.get(symbol, "Unknown")
            rows.append(
                row
            )

    panel = pd.DataFrame(rows).sort_values(["date", "symbol"]).reset_index(drop=True)
    validate_price_panel(panel)
    return panel
