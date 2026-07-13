from __future__ import annotations

import math

import pandas as pd


def equity_curve(returns: pd.Series) -> pd.Series:
    """Convert periodic returns into a cumulative NAV series."""

    return (1 + returns.fillna(0.0)).cumprod()


def drawdown_series(nav: pd.Series) -> pd.Series:
    """Calculate drawdown from a NAV series."""

    return nav / nav.cummax() - 1


def max_drawdown(returns: pd.Series) -> float:
    """Return the worst drawdown for periodic returns."""

    nav = equity_curve(returns)
    return float(drawdown_series(nav).min()) if not nav.empty else float("nan")


def rolling_sharpe(
    returns: pd.Series,
    window: int = 60,
    periods_per_year: int = 252,
) -> pd.Series:
    """Calculate rolling annualized Sharpe ratio."""

    vol = returns.rolling(window).std(ddof=1)
    return returns.rolling(window).mean() / vol * math.sqrt(periods_per_year)


def performance_summary(
    returns: pd.DataFrame | pd.Series,
    return_col: str = "net_return",
    periods_per_year: int = 252,
) -> dict[str, float]:
    """Compute common research performance metrics."""

    series = returns[return_col] if isinstance(returns, pd.DataFrame) else returns
    series = series.dropna()
    if series.empty:
        return {
            "total_return": float("nan"),
            "annualized_return": float("nan"),
            "annualized_volatility": float("nan"),
            "sharpe": float("nan"),
            "max_drawdown": float("nan"),
            "win_rate": float("nan"),
            "mean_turnover": float("nan"),
            "periods_per_year": float(periods_per_year),
        }

    total_return = float((1 + series).prod() - 1)
    annualized_return = float((1 + total_return) ** (periods_per_year / len(series)) - 1)
    annualized_volatility = float(series.std(ddof=1) * math.sqrt(periods_per_year))
    sharpe = float(series.mean() / series.std(ddof=1) * math.sqrt(periods_per_year)) if series.std(ddof=1) > 0 else float("nan")
    summary = {
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": annualized_volatility,
        "sharpe": sharpe,
        "max_drawdown": max_drawdown(series),
        "win_rate": float((series > 0).mean()),
        "skew": float(series.skew()),
        "kurtosis": float(series.kurtosis()),
        "n_periods": float(len(series)),
        "periods_per_year": float(periods_per_year),
    }
    if isinstance(returns, pd.DataFrame) and "turnover" in returns.columns:
        summary["mean_turnover"] = float(returns["turnover"].mean())
    else:
        summary["mean_turnover"] = float("nan")
    return summary
