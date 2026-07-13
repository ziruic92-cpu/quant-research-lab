from __future__ import annotations

import numpy as np
import pandas as pd


def _new_name(factor_col: str, suffix: str, name: str | None) -> str:
    return name or f"{factor_col}_{suffix}"


def winsorize_by_date(
    panel: pd.DataFrame,
    factor_col: str,
    lower: float = 0.01,
    upper: float = 0.99,
    name: str | None = None,
) -> pd.DataFrame:
    """Winsorize a factor cross-sectionally within each date."""

    if not 0 <= lower < upper <= 1:
        raise ValueError("lower and upper must satisfy 0 <= lower < upper <= 1")
    out = panel.copy()
    out_name = _new_name(factor_col, "winsor", name)

    def transform(s: pd.Series) -> pd.Series:
        if s.dropna().empty:
            return s
        return s.clip(lower=s.quantile(lower), upper=s.quantile(upper))

    out[out_name] = out.groupby("date", sort=False)[factor_col].transform(transform)
    return out


def zscore_by_date(panel: pd.DataFrame, factor_col: str, name: str | None = None) -> pd.DataFrame:
    """Z-score a factor within each date; constant groups become NaN."""

    out = panel.copy()
    out_name = _new_name(factor_col, "z", name)

    def transform(s: pd.Series) -> pd.Series:
        std = s.std(ddof=0)
        if pd.isna(std) or std == 0:
            return pd.Series(np.nan, index=s.index)
        return (s - s.mean()) / std

    out[out_name] = out.groupby("date", sort=False)[factor_col].transform(transform)
    return out


def rank_by_date(
    panel: pd.DataFrame,
    factor_col: str,
    ascending: bool = True,
    pct: bool = True,
    name: str | None = None,
) -> pd.DataFrame:
    """Rank a factor cross-sectionally within each date."""

    out = panel.copy()
    out_name = _new_name(factor_col, "rank", name)
    out[out_name] = out.groupby("date", sort=False)[factor_col].rank(ascending=ascending, pct=pct)
    return out


def demean_by_date(panel: pd.DataFrame, factor_col: str, name: str | None = None) -> pd.DataFrame:
    """Demean a factor within each date."""

    out = panel.copy()
    out_name = _new_name(factor_col, "demean", name)
    out[out_name] = out[factor_col] - out.groupby("date", sort=False)[factor_col].transform("mean")
    return out


def fillna_by_date_median(panel: pd.DataFrame, factor_col: str, name: str | None = None) -> pd.DataFrame:
    """Fill factor NaNs with the same-date median."""

    out = panel.copy()
    out_name = _new_name(factor_col, "fillmed", name)
    med = out.groupby("date", sort=False)[factor_col].transform("median")
    out[out_name] = out[factor_col].fillna(med)
    return out
