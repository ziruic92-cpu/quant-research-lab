from __future__ import annotations

import pandas as pd


def quantile_return_analysis(
    panel: pd.DataFrame,
    factor_col: str,
    forward_return_col: str,
    n_quantiles: int = 5,
    min_periods: int = 10,
) -> pd.DataFrame:
    """Analyze mean forward returns by same-date factor quantile."""

    if n_quantiles < 2:
        raise ValueError("n_quantiles must be at least 2")
    clean = panel[["date", "symbol", factor_col, forward_return_col]].dropna().copy()
    rows: list[dict[str, object]] = []
    for date, group in clean.groupby("date", sort=True):
        if len(group) < min_periods or group[factor_col].nunique() < 2:
            continue
        try:
            labels = pd.qcut(group[factor_col].rank(method="first"), q=n_quantiles, labels=False) + 1
        except ValueError:
            continue
        tmp = group.assign(quantile=labels.astype(int))
        grouped = tmp.groupby("quantile", sort=True)[forward_return_col]
        for quantile, values in grouped:
            rows.append(
                {
                    "date": date,
                    "quantile": int(quantile),
                    "mean_forward_return": float(values.mean()),
                    "count": int(values.count()),
                }
            )
    return pd.DataFrame(rows, columns=["date", "quantile", "mean_forward_return", "count"])


def top_bottom_spread(quantile_returns: pd.DataFrame) -> pd.DataFrame:
    """Compute top-minus-bottom quantile return spread by date."""

    if quantile_returns.empty:
        return pd.DataFrame(columns=["date", "top_return", "bottom_return", "spread"])
    rows: list[dict[str, object]] = []
    for date, group in quantile_returns.groupby("date", sort=True):
        top_q = group["quantile"].max()
        bottom_q = group["quantile"].min()
        top = group.loc[group["quantile"] == top_q, "mean_forward_return"].mean()
        bottom = group.loc[group["quantile"] == bottom_q, "mean_forward_return"].mean()
        rows.append({"date": date, "top_return": float(top), "bottom_return": float(bottom), "spread": float(top - bottom)})
    return pd.DataFrame(rows, columns=["date", "top_return", "bottom_return", "spread"])
