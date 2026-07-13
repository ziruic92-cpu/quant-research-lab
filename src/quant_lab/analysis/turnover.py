from __future__ import annotations

import pandas as pd


def factor_coverage(panel: pd.DataFrame, factor_col: str) -> pd.DataFrame:
    """Return daily valid factor coverage."""

    rows = []
    for date, group in panel.groupby("date", sort=True):
        n_total = len(group)
        n_valid = int(group[factor_col].notna().sum())
        rows.append({"date": date, "n_total": n_total, "n_valid": n_valid, "coverage": n_valid / n_total if n_total else float("nan")})
    return pd.DataFrame(rows, columns=["date", "n_total", "n_valid", "coverage"])


def factor_rank_autocorrelation(panel: pd.DataFrame, factor_col: str, lag: int = 1) -> pd.DataFrame:
    """Measure cross-sectional factor rank stability through time."""

    if lag <= 0:
        raise ValueError("lag must be positive")
    clean = panel[["date", "symbol", factor_col]].dropna().copy()
    ranks = clean.assign(rank=clean.groupby("date", sort=False)[factor_col].rank(pct=True))
    wide = ranks.pivot(index="date", columns="symbol", values="rank").sort_index()
    rows = []
    for i in range(lag, len(wide)):
        prev = wide.iloc[i - lag]
        curr = wide.iloc[i]
        joined = pd.concat([prev, curr], axis=1, keys=["prev", "curr"]).dropna()
        corr = joined["prev"].corr(joined["curr"], method="spearman") if len(joined) >= 2 else float("nan")
        rows.append({"date": wide.index[i], "rank_autocorr": float(corr) if pd.notna(corr) else float("nan"), "n": int(len(joined))})
    return pd.DataFrame(rows, columns=["date", "rank_autocorr", "n"])


def quantile_turnover(
    panel: pd.DataFrame,
    factor_col: str,
    quantile: int,
    n_quantiles: int = 5,
) -> pd.DataFrame:
    """Measure how much membership changes for one factor quantile."""

    if quantile < 1 or quantile > n_quantiles:
        raise ValueError("quantile must be between 1 and n_quantiles")
    clean = panel[["date", "symbol", factor_col]].dropna().copy()
    memberships: list[tuple[object, set[str]]] = []
    for date, group in clean.groupby("date", sort=True):
        if len(group) < n_quantiles or group[factor_col].nunique() < 2:
            continue
        labels = pd.qcut(group[factor_col].rank(method="first"), q=n_quantiles, labels=False) + 1
        members = set(group.loc[labels == quantile, "symbol"].astype(str))
        memberships.append((date, members))
    rows = []
    previous: set[str] | None = None
    for date, members in memberships:
        if previous is None:
            turnover = 1.0 if members else 0.0
        else:
            union = members | previous
            turnover = 1 - len(members & previous) / len(union) if union else 0.0
        rows.append({"date": date, "turnover": float(turnover), "n_names": int(len(members))})
        previous = members
    return pd.DataFrame(rows, columns=["date", "turnover", "n_names"])
