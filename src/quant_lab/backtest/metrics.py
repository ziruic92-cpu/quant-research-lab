from __future__ import annotations

import math

import pandas as pd
import numpy as np


def account_performance_metrics(
    history: pd.DataFrame,
    trades: pd.DataFrame,
    periods_per_year: int = 252,
) -> dict[str, float]:
    """Calculate account-level return, risk, turnover and daily win rate."""

    if history.empty:
        raise ValueError("portfolio history must be non-empty")
    returns = pd.to_numeric(history["daily_return"], errors="raise")
    nav = pd.to_numeric(history["nav"], errors="raise")
    if not np.isfinite(returns).all() or not np.isfinite(nav).all() or (nav <= 0).any():
        raise ValueError('account metrics require finite returns and positive finite NAV')
    total_return = float(nav.iloc[-1] - 1.0)
    annual_return = float((1.0 + total_return) ** (periods_per_year / max(len(returns) - 1, 1)) - 1.0)
    volatility = float(returns.std(ddof=1) * math.sqrt(periods_per_year)) if len(returns) > 1 else 0.0
    sharpe = float(returns.mean() / returns.std(ddof=1) * math.sqrt(periods_per_year)) if returns.std(ddof=1) > 0 else float("nan")
    drawdown = nav / nav.cummax() - 1.0
    max_drawdown = float(drawdown.min())
    calmar = annual_return / abs(max_drawdown) if max_drawdown < 0 else float("nan")
    traded_notional = float((trades["price"] * trades["quantity"]).sum()) if not trades.empty else 0.0
    turnover = traded_notional / float(history["total_asset"].mean()) if history["total_asset"].mean() > 0 else 0.0
    active_returns = returns.iloc[1:]
    win_rate = float((active_returns > 0).mean()) if len(active_returns) else float("nan")
    return {
        "total_return": total_return,
        "annual_return": annual_return,
        "annual_volatility": volatility,
        "sharpe_ratio": sharpe,
        "max_drawdown": max_drawdown,
        "calmar_ratio": calmar,
        "turnover": turnover,
        "win_rate": win_rate,
    }
