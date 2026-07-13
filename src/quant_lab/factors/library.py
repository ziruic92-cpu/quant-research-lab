from __future__ import annotations

import pandas as pd

from quant_lab.factors.technical import (
    add_momentum_factor,
    add_moving_average_ratio,
    add_reversal_factor,
    add_rsi_factor,
    add_simple_returns,
    add_volatility_factor,
)


def build_factor_panel(panel: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    """Build a default technical factor panel for examples and tests."""

    cfg = config or {}
    out = add_simple_returns(panel, price_col=cfg.get("price_col", "adj_close"))
    out = add_momentum_factor(out, lookback=cfg.get("momentum_lookback", 20), skip=cfg.get("skip", 1))
    out = add_reversal_factor(out, lookback=cfg.get("reversal_lookback", 5), skip=cfg.get("skip", 1))
    out = add_volatility_factor(out, lookback=cfg.get("volatility_lookback", 20))
    out = add_moving_average_ratio(
        out,
        short_window=cfg.get("ma_short", 5),
        long_window=cfg.get("ma_long", 20),
    )
    out = add_rsi_factor(out, lookback=cfg.get("rsi_lookback", 14))
    return out
