"""Backtesting utilities."""

from quant_lab.backtest.benchmark import benchmark_nav, compare_with_benchmark
from quant_lab.backtest.broker import Broker
from quant_lab.backtest.cash import CashAccount
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.costs import CostModel
from quant_lab.backtest.costs import apply_slippage, apply_transaction_costs, calculate_turnover
from quant_lab.backtest.engine import AccountBacktestEngine, AccountBacktestResult, run_factor_backtest
from quant_lab.backtest.fill import Fill
from quant_lab.backtest.metrics import account_performance_metrics
from quant_lab.backtest.order import Order, OrderSide, OrderStatus
from quant_lab.backtest.performance import (
    drawdown_series,
    equity_curve,
    max_drawdown,
    performance_summary,
    rolling_sharpe,
)
from quant_lab.backtest.portfolio import (
    Portfolio,
    compute_holding_period_portfolio_returns,
    compute_portfolio_returns,
    infer_forward_return_horizon,
    top_quantile_long_only_returns,
)
from quant_lab.backtest.position import Position
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.backtest.weights import build_long_short_quantile_weights, build_top_quantile_weights

__all__ = [
    "apply_slippage",
    "apply_transaction_costs",
    "AccountBacktestConfig",
    "AccountBacktestEngine",
    "AccountBacktestResult",
    "account_performance_metrics",
    "benchmark_nav",
    "Broker",
    "CashAccount",
    "compare_with_benchmark",
    "CostModel",
    "Fill",
    "build_long_short_quantile_weights",
    "build_top_quantile_weights",
    "calculate_turnover",
    "compute_holding_period_portfolio_returns",
    "compute_portfolio_returns",
    "drawdown_series",
    "equity_curve",
    "max_drawdown",
    "Order",
    "OrderSide",
    "OrderStatus",
    "Portfolio",
    "Position",
    "performance_summary",
    "infer_forward_return_horizon",
    "rolling_sharpe",
    "run_factor_backtest",
    "Signal",
    "SignalAction",
    "top_quantile_long_only_returns",
]
