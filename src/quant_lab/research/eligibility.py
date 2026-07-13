from __future__ import annotations

import pandas as pd


def evaluate_eligibility(
    features: pd.DataFrame,
    *,
    list_dates: dict[str, str],
    trend_lookback: int,
    minimum_average_amount_cny: float,
    split_start: str,
    split_end: str,
) -> pd.DataFrame:
    """Evaluate eligibility using information available by the decision close."""

    out = features.copy()
    out["date"] = pd.to_datetime(out["date"])
    start, end = pd.Timestamp(split_start), pd.Timestamp(split_end)
    out = out.loc[out["date"].between(start, end)].copy()
    out["verified_list_date"] = out["symbol"].map(list_dates).map(pd.Timestamp)
    out["listed"] = out["date"] >= out["verified_list_date"]
    out["history_ready"] = out["symbol_observation_number"] >= trend_lookback
    out["momentum_ready"] = out["momentum_60_5"].notna()
    out["trend_ready"] = out["sma_120"].notna()
    out["liquidity_ready"] = out["average_amount_20"].notna()
    out["trend_pass"] = out["trend_ready"] & (out["adj_close"] > out["sma_120"])
    out["liquidity_pass"] = out["liquidity_ready"] & (
        out["average_amount_20"] >= float(minimum_average_amount_cny)
    )
    flags = [
        "listed", "history_ready", "momentum_ready", "trend_ready", "liquidity_ready",
        "trend_pass", "liquidity_pass",
    ]
    out["eligible"] = out[flags].all(axis=1)
    out["exclusion_reason"] = out.apply(lambda row: "ELIGIBLE" if row["eligible"] else "|".join(
        name for name in flags if not bool(row[name])
    ), axis=1)
    return out
