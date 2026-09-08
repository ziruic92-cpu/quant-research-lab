from __future__ import annotations

import math

import numpy as np
import pandas as pd


def audited_metrics(
    history: pd.DataFrame,
    trades: pd.DataFrame,
    benchmark_history: pd.DataFrame,
    zero_cost_history: pd.DataFrame,
    periods_per_year: int = 252,
) -> dict[str, float]:
    if history.empty or benchmark_history.empty or zero_cost_history.empty:
        raise ValueError("metrics inputs must be non-empty")
    expected_dates = pd.to_datetime(history['date']).reset_index(drop=True)
    for frame in (history, benchmark_history, zero_cost_history):
        dates = pd.to_datetime(frame['date']).reset_index(drop=True)
        values = pd.to_numeric(frame['nav'], errors='raise')
        if (dates.isna().any() or dates.duplicated().any() or not dates.is_monotonic_increasing
                or not dates.equals(expected_dates) or not np.isfinite(values).all() or (values <= 0).any()):
            raise ValueError('metrics dates/NAV invalid or unaligned')
    returns = pd.to_numeric(history["daily_return"], errors="raise")
    if not np.isfinite(returns).all() or float(returns.iloc[0]) != 0.0:
        raise ValueError("daily returns must be complete with first return equal to zero")
    nav = pd.to_numeric(history["nav"], errors="raise")
    active = returns.iloc[1:]
    observations = max(len(active), 1)
    total_return = float(nav.iloc[-1] - 1.0)
    cagr = float(nav.iloc[-1] ** (periods_per_year / observations) - 1.0)
    standard_deviation = float(active.std(ddof=1)) if len(active) > 1 else 0.0
    volatility = standard_deviation * math.sqrt(periods_per_year)
    sharpe = float(active.mean() / standard_deviation * math.sqrt(periods_per_year)) if standard_deviation > 0 else float("nan")
    downside_deviation = float(np.sqrt(np.mean(np.minimum(active.to_numpy(), 0.0) ** 2))) if len(active) else 0.0
    sortino = float(active.mean() / downside_deviation * math.sqrt(periods_per_year)) if downside_deviation > 0 else float("nan")
    drawdown = nav / nav.cummax() - 1.0
    duration = max_drawdown_duration(drawdown)
    monthly = (1.0 + returns).groupby(pd.to_datetime(history['date']).dt.to_period('M')).prod() - 1.0
    traded_notional = float(trades["notional"].abs().sum()) if not trades.empty else 0.0
    turnover = traded_notional / float(history["total_asset"].mean())

    strategy_daily = history.set_index(pd.to_datetime(history["date"]))["nav"].pct_change().fillna(0.0)
    benchmark_daily = benchmark_history.set_index(pd.to_datetime(benchmark_history["date"]))["nav"].pct_change().fillna(0.0)
    benchmark_daily = benchmark_daily.reindex(strategy_daily.index)
    if benchmark_daily.isna().any():
        raise ValueError("benchmark return alignment failed")
    active_daily = strategy_daily - benchmark_daily
    active_std = float(active_daily.std(ddof=1))
    tracking_error = active_std * math.sqrt(periods_per_year)
    information_ratio = float(active_daily.mean() / active_std * math.sqrt(periods_per_year)) if active_std > 0 else float("nan")
    maximum_drawdown = float(drawdown.min())
    return {
        "total_return": total_return,
        "cagr": cagr,
        "annual_volatility": volatility,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "maximum_drawdown": maximum_drawdown,
        "drawdown_duration_trading_days": duration,
        "calmar_ratio": cagr / abs(maximum_drawdown) if maximum_drawdown < 0 else float("nan"),
        "monthly_win_rate": float((monthly > 0).mean()) if len(monthly) else float("nan"),
        "turnover": turnover,
        "cost_drag": float(zero_cost_history["nav"].iloc[-1] - nav.iloc[-1]),
        "benchmark_return": float(benchmark_history["nav"].iloc[-1] - 1.0),
        "tracking_error": tracking_error,
        "information_ratio": information_ratio,
    }


def max_drawdown_duration(drawdown: pd.Series) -> int:
    longest = current = 0
    for value in drawdown:
        current = current + 1 if float(value) < 0 else 0
        longest = max(longest, current)
    return int(longest)
