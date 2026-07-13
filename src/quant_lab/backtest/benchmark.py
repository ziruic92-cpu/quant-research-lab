from __future__ import annotations

import pandas as pd


def benchmark_nav(panel: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Build a total-return benchmark NAV from adjusted closes."""

    required = {"date", "symbol", "adj_close"}
    missing = required.difference(panel.columns)
    if missing:
        raise ValueError(f"panel missing benchmark columns: {sorted(missing)}")
    rows = panel.loc[panel["symbol"].astype(str) == str(symbol), ["date", "adj_close"]].copy()
    if rows.empty:
        raise ValueError(f"benchmark symbol not found: {symbol}")
    rows["date"] = pd.to_datetime(rows["date"])
    rows = rows.sort_values("date").drop_duplicates("date", keep=False)
    rows["benchmark_nav"] = rows["adj_close"] / rows["adj_close"].iloc[0]
    return rows[["date", "benchmark_nav"]]


def compare_with_benchmark(history: pd.DataFrame, benchmark: pd.DataFrame) -> pd.DataFrame:
    """Align strategy and benchmark NAV and calculate excess return."""

    out = history[["date", "nav"]].merge(benchmark, on="date", how="left")
    if out["benchmark_nav"].isna().any():
        raise ValueError("benchmark has missing dates after alignment")
    out = out.rename(columns={"nav": "strategy_nav"})
    out["excess_return"] = out["strategy_nav"] / out["benchmark_nav"] - 1.0
    return out
