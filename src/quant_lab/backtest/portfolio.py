from __future__ import annotations

import re

import pandas as pd

from quant_lab.backtest.cash import CashAccount
from quant_lab.backtest.costs import apply_transaction_costs, calculate_turnover
from quant_lab.backtest.fill import Fill
from quant_lab.backtest.corporate_actions import CorporateActionEvent
from quant_lab.backtest.order import OrderSide
from quant_lab.backtest.performance import performance_summary
from quant_lab.backtest.position import Position
from quant_lab.backtest.weights import build_top_quantile_weights


class Portfolio:
    """Long-only cash and position account used by AccountBacktestEngine."""

    def __init__(self, initial_cash: float) -> None:
        self.initial_cash = float(initial_cash)
        self.cash_account = CashAccount(float(initial_cash))
        self.positions: dict[str, Position] = {}
        self.entitlements: dict[str, int] = {}
        self.receivables: dict[str, float] = {}
        self.realized_pnl = 0.0
        self.dividend_income = 0.0
        self.total_asset = float(initial_cash)
        self.nav = 1.0

    @property
    def cash(self) -> float:
        return self.cash_account.balance

    def shares(self, symbol: str) -> int:
        return self.positions.get(symbol, Position(symbol)).shares

    def apply_fill(self, fill: Fill) -> None:
        current = self.positions.get(fill.symbol, Position(fill.symbol))
        new_position = Position(current.symbol, current.shares, current.avg_cost, current.market_value)
        realized_change = 0.0
        if fill.side is OrderSide.BUY:
            cash_change = -(fill.notional + fill.total_fees)
            if self.cash + cash_change < -1e-9:
                raise ValueError("insufficient cash")
            previous_cost = new_position.avg_cost * new_position.shares
            new_position.shares += fill.quantity
            new_position.avg_cost = (previous_cost + fill.notional + fill.total_fees) / new_position.shares
        else:
            if fill.quantity > new_position.shares:
                raise ValueError("sell quantity exceeds position")
            cost_basis = new_position.avg_cost * fill.quantity
            cash_change = fill.notional - fill.total_fees
            realized_change = cash_change - cost_basis
            new_position.sell(fill.quantity)
        new_cash = self.cash + cash_change
        if new_cash < -1e-9 or new_position.shares < 0:
            raise ValueError("atomic fill would create an invalid account state")
        self.cash_account.balance = max(new_cash, 0.0)
        self.positions[fill.symbol] = new_position
        self.realized_pnl += realized_change

    @property
    def receivable_total(self) -> float:
        return float(sum(self.receivables.values()))

    def capture_entitlement(self, event: CorporateActionEvent) -> int:
        quantity = self.shares(event.symbol)
        if event.event_id in self.entitlements:
            raise ValueError(f"duplicate entitlement capture: {event.event_id}")
        self.entitlements[event.event_id] = quantity
        return quantity

    def declare_receivable(self, event: CorporateActionEvent) -> float:
        if event.event_id not in self.entitlements:
            raise ValueError(f"missing record-date entitlement: {event.event_id}")
        if event.event_id in self.receivables:
            raise ValueError(f"duplicate receivable declaration: {event.event_id}")
        amount = self.entitlements[event.event_id] * float(event.cash_per_share or 0.0)
        self.receivables[event.event_id] = amount
        self.dividend_income += amount
        return amount

    def pay_receivable(self, event: CorporateActionEvent) -> float:
        if event.event_id not in self.receivables:
            raise ValueError(f"missing receivable on pay date: {event.event_id}")
        amount = self.receivables.pop(event.event_id)
        self.cash_account.credit(amount)
        return amount

    def apply_share_event(self, event: CorporateActionEvent) -> tuple[int, int]:
        position = self.positions.setdefault(event.symbol, Position(event.symbol))
        return position.apply_adjustment_ratio(float(event.share_ratio), event.rounding_rule)

    def mark_to_market(self, close_prices: dict[str, float]) -> tuple[float, float]:
        market_value = 0.0
        for symbol, position in self.positions.items():
            if position.shares and symbol not in close_prices:
                raise ValueError(f"missing raw close for held symbol={symbol}")
            market_value += position.mark(float(close_prices.get(symbol, 0.0)))
        self.total_asset = self.cash + self.receivable_total + market_value
        self.nav = self.total_asset / self.initial_cash
        return market_value, self.total_asset


def infer_forward_return_horizon(return_col: str, default: int = 1) -> int:
    """Infer holding horizon from names such as fwd_ret_5d."""

    match = re.search(r"fwd_ret_(\d+)d", return_col)
    return int(match.group(1)) if match else default


def compute_portfolio_returns(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    return_col: str,
    transaction_cost_bps: float = 0.0,
) -> pd.DataFrame:
    """Aggregate symbol-level returns into portfolio-level returns."""

    required_weights = {"date", "symbol", "weight"}
    required_returns = {"date", "symbol", return_col}
    missing_weights = required_weights.difference(weights.columns)
    missing_returns = required_returns.difference(returns.columns)
    if missing_weights:
        raise ValueError(f"weights missing required columns: {sorted(missing_weights)}")
    if missing_returns:
        raise ValueError(f"returns missing required columns: {sorted(missing_returns)}")

    clean_weights = weights[["date", "symbol", "weight"]].copy()
    clean_returns = returns[["date", "symbol", return_col]].copy()
    merged = clean_weights.merge(clean_returns, on=["date", "symbol"], how="inner")
    if merged.empty:
        return pd.DataFrame(
            columns=["date", "gross_return", "turnover", "transaction_cost", "net_return", "nav", "n_holdings"]
        )

    merged["weighted_return"] = merged["weight"] * merged[return_col]
    gross = (
        merged.groupby("date", sort=True)
        .agg(gross_return=("weighted_return", "sum"), n_holdings=("symbol", "nunique"))
        .reset_index()
    )
    turnover = calculate_turnover(clean_weights)
    out = apply_transaction_costs(
        returns=gross,
        turnover=turnover,
        transaction_cost_bps=transaction_cost_bps,
        return_col="gross_return",
    )
    out["nav"] = (1 + out["net_return"].fillna(0.0)).cumprod()
    return out[["date", "gross_return", "turnover", "transaction_cost", "net_return", "nav", "n_holdings"]]


def compute_holding_period_portfolio_returns(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    return_col: str,
    holding_period: int,
    rebalance_every: int | None = None,
    transaction_cost_bps: float = 0.0,
) -> pd.DataFrame:
    """Aggregate non-overlapping holding-period returns.

    A column like fwd_ret_5d is a 5-day holding-period label, not a daily
    return. This helper selects signal dates every holding_period rows by
    default so the resulting return series can be compounded and annualized as
    non-overlapping periods.
    """

    if holding_period <= 0:
        raise ValueError("holding_period must be positive")
    rebalance_step = rebalance_every or holding_period
    if rebalance_step <= 0:
        raise ValueError("rebalance_every must be positive")

    clean_weights = weights.copy()
    clean_weights["date"] = pd.to_datetime(clean_weights["date"])
    unique_dates = pd.Index(clean_weights["date"].sort_values().unique())
    rebalance_dates = set(unique_dates[::rebalance_step])
    selected_weights = clean_weights[clean_weights["date"].isin(rebalance_dates)].copy()
    out = compute_portfolio_returns(
        weights=selected_weights,
        returns=returns,
        return_col=return_col,
        transaction_cost_bps=transaction_cost_bps,
    )
    if out.empty:
        out["holding_period"] = pd.Series(dtype="int64")
        out["rebalance_every"] = pd.Series(dtype="int64")
        return out
    out["holding_period"] = holding_period
    out["rebalance_every"] = rebalance_step
    return out


def top_quantile_long_only_returns(
    panel: pd.DataFrame,
    factor_col: str,
    forward_return_col: str,
    top_quantile: float = 0.2,
    transaction_cost_bps: float = 0.0,
    holding_period: int | None = None,
    rebalance_every: int | None = None,
) -> pd.DataFrame:
    """Backtest equal-weight top-quantile long-only holding-period returns.

    By default a label like fwd_ret_5d is evaluated on non-overlapping 5-day
    rebalance dates. This keeps the NAV and annualized metrics aligned with the
    holding-period label instead of treating 5-day returns as daily returns.
    """

    weights = build_top_quantile_weights(panel, factor_col=factor_col, top_quantile=top_quantile)
    horizon = holding_period or infer_forward_return_horizon(forward_return_col)
    return compute_holding_period_portfolio_returns(
        weights=weights,
        returns=panel[["date", "symbol", forward_return_col]].dropna(),
        return_col=forward_return_col,
        holding_period=horizon,
        rebalance_every=rebalance_every,
        transaction_cost_bps=transaction_cost_bps,
    )
