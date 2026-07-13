from __future__ import annotations

import math

import pandas as pd


def daily_information_coefficient(
    panel: pd.DataFrame,
    factor_col: str,
    forward_return_col: str,
    method: str = "spearman",
    min_periods: int = 3,
) -> pd.DataFrame:
    """Compute daily cross-sectional IC or RankIC.

    Spearman correlation is RankIC. Pearson correlation is linear IC.
    Returns columns: date, ic, n.
    """

    if method not in {"spearman", "pearson"}:
        raise ValueError("method must be 'spearman' or 'pearson'")
    missing = [col for col in ["date", factor_col, forward_return_col] if col not in panel.columns]
    if missing:
        raise ValueError(f"missing required columns: {missing}")

    clean = panel[["date", factor_col, forward_return_col]].dropna().copy()

    if clean.empty:
        return pd.DataFrame(columns=["date", "ic", "n"])
    rows: list[dict[str, object]] = []
    for date, group in clean.groupby("date", sort=True):
        n = len(group)
        if n < min_periods or group[factor_col].nunique() < 2 or group[forward_return_col].nunique() < 2:
            ic = float("nan")
        else:
            ic = float(group[factor_col].corr(group[forward_return_col], method=method))
        rows.append({"date": date, "ic": ic, "n": n})
    return pd.DataFrame(rows, columns=["date", "ic", "n"])


def information_coefficient_summary(ic: pd.DataFrame) -> dict[str, float]:
    """Summarize IC time series with mean, t-stat, positive rate, and IR."""

    if "ic" not in ic.columns:
        raise ValueError("ic DataFrame must contain column 'ic'")
    values = ic["ic"].dropna()
    n_days = int(values.shape[0])
    if n_days == 0:
        return {
            "mean": float("nan"),
            "std": float("nan"),
            "t_stat": float("nan"),
            "positive_rate": float("nan"),
            "n_days": 0.0,
            "ir": float("nan"),
        }
    mean = float(values.mean())
    std = float(values.std(ddof=1)) if n_days > 1 else float("nan")
    t_stat = mean / (std / math.sqrt(n_days)) if std and not math.isnan(std) else float("nan")
    ir = mean / std if std and not math.isnan(std) else float("nan")
    return {
        "mean": mean,
        "std": std,
        "t_stat": float(t_stat),
        "positive_rate": float((values > 0).mean()),
        "n_days": float(n_days),
        "ir": float(ir),
    }
