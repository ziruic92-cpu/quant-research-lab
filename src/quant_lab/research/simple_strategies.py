from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant_lab.strategies.base import TargetPortfolio


SCORE_COLUMNS = {
    "momentum": "momentum",
    "negative_short_return": "negative_short_return",
    "trend_strength": "trend_strength",
    "negative_volatility": "negative_volatility",
    "volatility_adjusted_momentum": "volatility_adjusted_momentum",
    "inverse_volatility": "inverse_volatility",
}


def build_simple_strategy_features(
    panel: pd.DataFrame,
    *,
    momentum_lookback: int = 60,
    momentum_skip: int = 5,
    short_return_lookback: int = 5,
    trend_lookback: int = 120,
    volatility_lookback: int = 60,
    liquidity_lookback: int = 20,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Build trailing ETF features using observations available by decision close t."""

    lookbacks = [
        momentum_lookback,
        momentum_skip,
        short_return_lookback,
        trend_lookback,
        volatility_lookback,
        liquidity_lookback,
        periods_per_year,
    ]
    if any(value <= 0 for value in lookbacks) or momentum_lookback <= momentum_skip:
        raise ValueError("invalid simple-strategy lookback")
    required = {"date", "symbol", "adj_close", "amount"}
    missing = required.difference(panel.columns)
    if missing:
        raise ValueError(f"simple-strategy panel missing columns: {sorted(missing)}")

    out = panel.copy()
    out["date"] = pd.to_datetime(out["date"])
    out["symbol"] = out["symbol"].astype(str)
    out = out.sort_values(["symbol", "date"]).reset_index(drop=True)
    grouped = out.groupby("symbol", sort=False)
    out["momentum"] = (
        grouped["adj_close"].shift(momentum_skip)
        / grouped["adj_close"].shift(momentum_lookback)
        - 1.0
    )
    out["short_return"] = (
        out["adj_close"] / grouped["adj_close"].shift(short_return_lookback) - 1.0
    )
    out["sma"] = grouped["adj_close"].transform(
        lambda values: values.rolling(trend_lookback, min_periods=trend_lookback).mean()
    )
    out["trend_strength"] = out["adj_close"] / out["sma"] - 1.0
    out["daily_return"] = grouped["adj_close"].pct_change(fill_method=None)
    out["annualized_volatility"] = out.groupby("symbol", sort=False)["daily_return"].transform(
        lambda values: values.rolling(
            volatility_lookback, min_periods=volatility_lookback
        ).std(ddof=1) * math.sqrt(periods_per_year)
    )
    positive_volatility = out["annualized_volatility"].where(out["annualized_volatility"] > 0)
    out["volatility_adjusted_momentum"] = out["momentum"] / positive_volatility
    out["inverse_volatility"] = 1.0 / positive_volatility
    out["negative_short_return"] = -out["short_return"]
    out["negative_volatility"] = -out["annualized_volatility"]
    out["average_amount"] = grouped["amount"].transform(
        lambda values: values.rolling(liquidity_lookback, min_periods=liquidity_lookback).mean()
    )
    out["symbol_observation_number"] = grouped.cumcount() + 1
    return out.sort_values(["date", "symbol"]).reset_index(drop=True)


def build_simple_strategy_targets(
    features: pd.DataFrame,
    rebalance_dates: list[pd.Timestamp],
    *,
    strategy: dict,
    list_dates: dict[str, str],
    minimum_average_amount_cny: float,
    split_start: str,
    split_end: str,
) -> tuple[pd.DataFrame, pd.DataFrame, list[TargetPortfolio]]:
    """Create deterministic long-only targets from one pre-registered score."""

    score_name = str(strategy["score"])
    if score_name not in SCORE_COLUMNS:
        raise ValueError(f"unsupported simple-strategy score: {score_name}")
    score_column = SCORE_COLUMNS[score_name]
    weighting = str(strategy["weighting"])
    if weighting not in {"equal_top_n", "inverse_volatility_all"}:
        raise ValueError(f"unsupported simple-strategy weighting: {weighting}")
    top_n = int(strategy["top_n"])
    if top_n <= 0:
        raise ValueError("top_n must be positive")

    start, end = pd.Timestamp(split_start), pd.Timestamp(split_end)
    eligible = features.loc[features["date"].between(start, end)].copy()
    eligible["verified_list_date"] = eligible["symbol"].map(list_dates).map(pd.Timestamp)
    eligible["listed"] = eligible["date"] >= eligible["verified_list_date"]
    eligible["liquidity_pass"] = (
        eligible["average_amount"].notna()
        & (eligible["average_amount"] >= float(minimum_average_amount_cny))
    )
    score_values = pd.to_numeric(eligible[score_column], errors="coerce")
    eligible["score"] = score_values
    eligible["score_ready"] = score_values.notna() & np.isfinite(score_values)
    require_positive_trend = bool(strategy.get("require_positive_trend", False))
    eligible["trend_pass"] = (
        eligible["trend_strength"].notna() & (eligible["trend_strength"] > 0.0)
        if require_positive_trend
        else True
    )
    eligible["eligible"] = (
        eligible["listed"]
        & eligible["liquidity_pass"]
        & eligible["score_ready"]
        & eligible["trend_pass"]
    )

    symbols = sorted(features["symbol"].astype(str).unique())
    ranking_rows: list[dict] = []
    weight_rows: list[dict] = []
    targets: list[TargetPortfolio] = []
    for decision_date in rebalance_dates:
        current = eligible.loc[
            (eligible["date"] == pd.Timestamp(decision_date)) & eligible["eligible"]
        ].copy()
        current = current.sort_values(
            ["score", "symbol"], ascending=[False, True]
        ).reset_index(drop=True)
        current["rank"] = range(1, len(current) + 1)
        selected = current.head(top_n).copy()
        selected_symbols = set(selected["symbol"])
        weights = {symbol: 0.0 for symbol in symbols}
        if weighting == "equal_top_n":
            slot_weight = 1.0 / top_n
            for symbol in selected_symbols:
                weights[str(symbol)] = slot_weight
        elif len(selected):
            raw = selected.set_index("symbol")["inverse_volatility"].astype(float)
            raw = raw.replace([np.inf, -np.inf], np.nan).dropna()
            total = float(raw.sum())
            if total > 0:
                for symbol, value in raw.items():
                    weights[str(symbol)] = float(value) / total

        for row in current.itertuples(index=False):
            ranking_rows.append({
                "date": pd.Timestamp(decision_date),
                "strategy": strategy["name"],
                "symbol": row.symbol,
                "score": float(row.score),
                "rank": int(row.rank),
                "selected": row.symbol in selected_symbols,
            })
        targets.append(TargetPortfolio(pd.Timestamp(decision_date), weights))
        for symbol, weight in weights.items():
            weight_rows.append({
                "date": pd.Timestamp(decision_date),
                "strategy": strategy["name"],
                "symbol": symbol,
                "target_weight": float(weight),
            })

    return pd.DataFrame(ranking_rows), pd.DataFrame(weight_rows), targets
