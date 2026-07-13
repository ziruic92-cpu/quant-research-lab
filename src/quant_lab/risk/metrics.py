from __future__ import annotations

import math

import pandas as pd


def value_at_risk(returns: pd.Series, level: float = 0.05) -> float:
    """Historical Value at Risk as a return quantile."""

    if not 0 < level < 1:
        raise ValueError("level must be in (0, 1)")
    series = returns.dropna()
    return float(series.quantile(level)) if not series.empty else float("nan")


def conditional_value_at_risk(returns: pd.Series, level: float = 0.05) -> float:
    """Historical expected shortfall below the VaR threshold."""

    series = returns.dropna()
    if series.empty:
        return float("nan")
    threshold = value_at_risk(series, level=level)
    tail = series[series <= threshold]
    return float(tail.mean()) if not tail.empty else float("nan")


def beta_to_benchmark(returns: pd.Series, benchmark_returns: pd.Series) -> float:
    """Estimate beta against a benchmark return series."""

    aligned = pd.concat([returns, benchmark_returns], axis=1).dropna()
    if len(aligned) < 2:
        return float("nan")
    cov = aligned.iloc[:, 0].cov(aligned.iloc[:, 1])
    var = aligned.iloc[:, 1].var()
    return float(cov / var) if var > 0 else float("nan")


def correlation_to_benchmark(returns: pd.Series, benchmark_returns: pd.Series) -> float:
    """Calculate return correlation against a benchmark."""

    aligned = pd.concat([returns, benchmark_returns], axis=1).dropna()
    return float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1])) if len(aligned) >= 2 else float("nan")


def tracking_error(
    returns: pd.Series,
    benchmark_returns: pd.Series,
    periods_per_year: int = 252,
) -> float:
    """Annualized tracking error."""

    active = pd.concat([returns, benchmark_returns], axis=1).dropna()
    if active.empty:
        return float("nan")
    diff = active.iloc[:, 0] - active.iloc[:, 1]
    return float(diff.std(ddof=1) * math.sqrt(periods_per_year))


def information_ratio(
    returns: pd.Series,
    benchmark_returns: pd.Series,
    periods_per_year: int = 252,
) -> float:
    """Annualized active return divided by annualized tracking error."""

    aligned = pd.concat([returns, benchmark_returns], axis=1).dropna()
    if aligned.empty:
        return float("nan")
    active = aligned.iloc[:, 0] - aligned.iloc[:, 1]
    te = active.std(ddof=1) * math.sqrt(periods_per_year)
    return float(active.mean() * periods_per_year / te) if te > 0 else float("nan")
