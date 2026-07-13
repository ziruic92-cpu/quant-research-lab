from __future__ import annotations

import pandas as pd


def build_momentum_trend_features(
    panel: pd.DataFrame,
    *,
    momentum_lookback: int,
    momentum_skip: int,
    trend_lookback: int,
    liquidity_lookback: int,
) -> pd.DataFrame:
    """Build trailing features using only each symbol's observations at or before t."""

    if momentum_lookback <= momentum_skip or min(trend_lookback, liquidity_lookback) <= 0:
        raise ValueError("invalid feature lookback")
    required = {"date", "symbol", "adj_close", "amount"}
    missing = required.difference(panel.columns)
    if missing:
        raise ValueError(f"feature panel missing columns: {sorted(missing)}")
    out = panel.copy()
    out["date"] = pd.to_datetime(out["date"])
    out = out.sort_values(["symbol", "date"]).reset_index(drop=True)
    grouped = out.groupby("symbol", sort=False)
    out["momentum_60_5"] = (
        grouped["adj_close"].shift(momentum_skip)
        / grouped["adj_close"].shift(momentum_lookback)
        - 1.0
    )
    out["sma_120"] = grouped["adj_close"].transform(
        lambda values: values.rolling(trend_lookback, min_periods=trend_lookback).mean()
    )
    out["average_amount_20"] = grouped["amount"].transform(
        lambda values: values.rolling(liquidity_lookback, min_periods=liquidity_lookback).mean()
    )
    out["symbol_observation_number"] = grouped.cumcount() + 1
    return out.sort_values(["date", "symbol"]).reset_index(drop=True)
