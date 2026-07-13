from __future__ import annotations

import math

import pandas as pd


def build_top_quantile_weights(
    panel: pd.DataFrame,
    factor_col: str,
    top_quantile: float = 0.2,
    min_names: int = 1,
) -> pd.DataFrame:
    """Build equal-weight long-only weights from the top factor bucket."""

    if not 0 < top_quantile <= 1:
        raise ValueError("top_quantile must be in (0, 1]")
    if min_names < 1:
        raise ValueError("min_names must be >= 1")

    clean = panel[["date", "symbol", factor_col]].dropna().copy()
    rows: list[pd.DataFrame] = []
    for date, group in clean.groupby("date", sort=True):
        group = group.sort_values(factor_col, ascending=False)
        n_select = max(min_names, math.ceil(len(group) * top_quantile))
        selected = group.head(min(n_select, len(group))).copy()
        selected["weight"] = 1.0 / len(selected)
        rows.append(selected[["date", "symbol", "weight"]])

    if not rows:
        return pd.DataFrame(columns=["date", "symbol", "weight"])
    return pd.concat(rows, ignore_index=True)


def build_long_short_quantile_weights(
    panel: pd.DataFrame,
    factor_col: str,
    quantile: float = 0.2,
    gross_exposure: float = 1.0,
    min_names: int = 1,
) -> pd.DataFrame:
    """Build equal-weight long-short weights from top and bottom factor buckets."""

    if not 0 < quantile <= 0.5:
        raise ValueError("quantile must be in (0, 0.5]")
    if gross_exposure <= 0:
        raise ValueError("gross_exposure must be positive")
    if min_names < 1:
        raise ValueError("min_names must be >= 1")

    clean = panel[["date", "symbol", factor_col]].dropna().copy()
    rows: list[pd.DataFrame] = []
    for date, group in clean.groupby("date", sort=True):
        group = group.sort_values(factor_col, ascending=False)
        n_select = max(min_names, math.ceil(len(group) * quantile))
        n_select = min(n_select, len(group) // 2) if len(group) > 1 else 1
        long_leg = group.head(n_select).copy()
        short_leg = group.tail(n_select).copy()
        long_leg["weight"] = gross_exposure / 2 / len(long_leg)
        short_leg["weight"] = -gross_exposure / 2 / len(short_leg)
        rows.append(pd.concat([long_leg, short_leg], ignore_index=True)[["date", "symbol", "weight"]])

    if not rows:
        return pd.DataFrame(columns=["date", "symbol", "weight"])
    return pd.concat(rows, ignore_index=True)
