from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import numpy as np

from quant_lab.backtest.broker import Broker
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import (
    CorporateActionEvent,
    CorporateActionType,
    adjusted_quantity,
    validate_event_coverage,
)
from quant_lab.backtest.costs import CostModel
from quant_lab.backtest.execution import PartialFillPolicy, add_lagged_liquidity
from quant_lab.backtest.metrics import account_performance_metrics
from quant_lab.backtest.order import Order, OrderSide, OrderStatus
from quant_lab.backtest.performance import performance_summary
from quant_lab.backtest.portfolio import (
    Portfolio,
    compute_holding_period_portfolio_returns,
    infer_forward_return_horizon,
)
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.backtest.weights import build_long_short_quantile_weights, build_top_quantile_weights


@dataclass(frozen=True)
class AccountBacktestResult:
    portfolio_history: pd.DataFrame
    trades: pd.DataFrame
    orders: pd.DataFrame
    metrics: dict[str, float]
    positions_daily: pd.DataFrame | None = None
    cash_ledger: pd.DataFrame | None = None
    corporate_actions: pd.DataFrame | None = None
    receivables: pd.DataFrame | None = None
    event_log: pd.DataFrame | None = None
    fee_ledger: pd.DataFrame | None = None
    execution_diagnostics: pd.DataFrame | None = None


class AccountBacktestEngine:
    """Long-only daily-bar account simulator with strict point-in-time execution."""

    def __init__(self, config: AccountBacktestConfig) -> None:
        self.config = config
        self.cost_model = CostModel(schedule=config.cost_schedule)
        self.execution_policy = config.execution_policy
        self._order_counter = 0

    def run(
        self,
        panel: pd.DataFrame,
        signals: list[Signal],
        corporate_actions: list[CorporateActionEvent] | None = None,
    ) -> AccountBacktestResult:
        self._order_counter = 0
        market = self._validate_panel(panel)
        events = list(corporate_actions or [])
        if self.config.apply_corporate_actions:
            if corporate_actions is None:
                raise ValueError("verified corporate-action event book is required")
            validate_event_coverage(market, events)
        elif events:
            raise ValueError("corporate actions supplied while accounting is disabled")

        market = add_lagged_liquidity(market, self.execution_policy.liquidity_lookback)
        dates = [pd.Timestamp(value) for value in pd.Index(market["date"].unique()).sort_values()]
        if not dates:
            raise ValueError("account-backtest panel is empty")
        date_position = {value: index for index, value in enumerate(dates)}
        signals_by_date = self._group_signals(signals, date_position)
        events_by_record = self._events_by_date(events, "record_date")
        events_by_ex = self._events_by_date(events, "ex_date")
        events_by_pay = self._events_by_date(events, "pay_date")
        # Apply share changes when raw prices first reflect the event. The
        # source effective date can precede that tradable observation date.
        share_events_by_accounting_date = self._events_by_date(
            events, "factor_observation_date"
        )

        portfolio = Portfolio(self.config.initial_cash)
        broker = Broker(self.cost_model)
        pending: dict[pd.Timestamp, list[Order]] = {}
        orders: list[Order] = []
        fills = []
        history: list[dict] = []
        position_history: list[dict] = []
        cash_history: list[dict] = []
        receivable_history: list[dict] = []
        event_log: list[dict] = []
        execution_diagnostics: list[dict] = []
        last_close_prices: dict[str, float] = {}
        applied_event_steps: set[tuple[str, str]] = set()
        previous_asset = self.config.initial_cash

        # The account starts entirely in cash. Record dates before the sample
        # therefore create a known zero entitlement, not an unknown holding.
        first_date = dates[0].date()
        for event in events:
            if event.record_date and event.record_date < first_date:
                portfolio.entitlements[event.event_id] = 0

        for current_ts in dates:
            current_date = current_ts.date()
            day = market.loc[market["date"] == current_ts].set_index("symbol")
            current_orders = pending.pop(current_ts, [])

            for event in share_events_by_accounting_date.get(current_date, []):
                self._apply_share_event(
                    event, portfolio, current_orders, pending, event_log, applied_event_steps, current_date
                )
            for event in events_by_ex.get(current_date, []):
                self._declare_receivable(event, portfolio, event_log, applied_event_steps, current_date)
            for event in events_by_pay.get(current_date, []):
                self._pay_receivable(event, portfolio, event_log, applied_event_steps, current_date)

            active_orders = sorted(current_orders, key=lambda order: order.side is OrderSide.BUY)
            for order in active_orders:
                carried = self._execute_order(
                    order, current_ts, day, portfolio, broker, fills, execution_diagnostics
                )
                if carried:
                    next_index = date_position[current_ts] + 1
                    if next_index < len(dates):
                        pending.setdefault(dates[next_index], []).append(order)
                    else:
                        order.cancel_remaining("NO_NEXT_TRADING_DAY", expired=True)

            last_close_prices.update(day["raw_close"].astype(float).to_dict())
            market_value, total_asset = portfolio.mark_to_market(last_close_prices)
            daily_return = total_asset / previous_asset - 1.0 if history else 0.0
            history.append({
                "date": current_ts,
                "cash": portfolio.cash,
                "receivables": portfolio.receivable_total,
                "market_value": market_value,
                "total_asset": total_asset,
                "equity": total_asset,
                "daily_return": daily_return,
                "nav": portfolio.nav,
            })
            previous_asset = total_asset
            cash_history.append({
                "date": current_ts, "cash": portfolio.cash,
                "receivables": portfolio.receivable_total, "total_asset": total_asset,
            })
            for event_id, amount in sorted(portfolio.receivables.items()):
                receivable_history.append({"date": current_ts, "event_id": event_id, "amount": amount})
            for symbol, position in sorted(portfolio.positions.items()):
                position_history.append({
                    "date": current_ts,
                    "symbol": symbol,
                    "shares": position.shares,
                    "avg_cost": position.avg_cost,
                    "market_value": position.market_value,
                    "weight": position.market_value / total_asset if total_asset > 0 else 0.0,
                })

            for event in events_by_record.get(current_date, []):
                self._capture_entitlement(event, portfolio, event_log, applied_event_steps, current_date)

            for signal in signals_by_date.get(current_ts, []):
                self._cancel_superseded_orders(signal.symbol, signal.date, pending)
                order = self._order_from_signal(signal, portfolio, day, last_close_prices)
                if order is None:
                    continue
                orders.append(order)
                next_index = date_position[current_ts] + 1
                if next_index >= len(dates):
                    order.reject("NO_NEXT_TRADING_DAY")
                else:
                    order.eligible_date = dates[next_index].date()
                    pending.setdefault(dates[next_index], []).append(order)

        return self._build_result(
            history, fills, orders, position_history, cash_history,
            receivable_history, event_log, execution_diagnostics,
        )

    @staticmethod
    def _group_signals(
        signals: list[Signal], date_position: dict[pd.Timestamp, int]
    ) -> dict[pd.Timestamp, list[Signal]]:
        grouped: dict[pd.Timestamp, list[Signal]] = {}
        for signal in signals:
            key = pd.Timestamp(signal.date)
            if key not in date_position:
                raise ValueError(f"signal date is not a trading day: {signal.date}")
            grouped.setdefault(key, []).append(signal)
        return grouped

    @staticmethod
    def _events_by_date(
        events: list[CorporateActionEvent], field: str
    ) -> dict[date, list[CorporateActionEvent]]:
        grouped: dict[date, list[CorporateActionEvent]] = {}
        for event in events:
            value = getattr(event, field)
            if value is not None:
                grouped.setdefault(value, []).append(event)
        return grouped

    def _apply_share_event(
        self,
        event: CorporateActionEvent,
        portfolio: Portfolio,
        current_orders: list[Order],
        pending: dict[pd.Timestamp, list[Order]],
        event_log: list[dict],
        applied: set[tuple[str, str]],
        current_date: date,
    ) -> None:
        if event.event_type not in {
            CorporateActionType.SHARE_SPLIT,
            CorporateActionType.SHARE_MERGE,
            CorporateActionType.UNIT_CONVERSION,
        }:
            return
        self._claim_event_step(event, "EFFECTIVE", applied)
        old_shares, new_shares = portfolio.apply_share_event(event)
        adjusted_orders = 0
        for order in current_orders + [order for values in pending.values() for order in values]:
            if order.symbol == event.symbol and order.remaining_quantity > 0:
                order.adjust_remaining(adjusted_quantity(
                    order.remaining_quantity, float(event.share_ratio), event.rounding_rule
                ))
                adjusted_orders += 1
        event_log.append({
            "date": current_date, "event_id": event.event_id, "symbol": event.symbol,
            "step": "EFFECTIVE", "event_type": event.event_type.value,
            "old_shares": old_shares, "new_shares": new_shares,
            "cash_amount": 0.0, "adjusted_pending_orders": adjusted_orders,
            "source_effective_date": event.effective_date,
            "factor_observation_date": event.factor_observation_date,
            "source": event.source, "source_hash": event.source_hash,
        })

    def _capture_entitlement(self, event, portfolio, event_log, applied, current_date) -> None:
        if event.event_type is not CorporateActionType.CASH_DISTRIBUTION:
            return
        self._claim_event_step(event, "RECORD", applied)
        quantity = portfolio.capture_entitlement(event)
        event_log.append({
            "date": current_date, "event_id": event.event_id, "symbol": event.symbol,
            "step": "RECORD", "event_type": event.event_type.value,
            "old_shares": quantity, "new_shares": quantity, "cash_amount": 0.0,
            "adjusted_pending_orders": 0, "source": event.source, "source_hash": event.source_hash,
        })

    def _declare_receivable(self, event, portfolio, event_log, applied, current_date) -> None:
        if event.event_type is not CorporateActionType.CASH_DISTRIBUTION:
            return
        self._claim_event_step(event, "EX", applied)
        amount = portfolio.declare_receivable(event)
        event_log.append({
            "date": current_date, "event_id": event.event_id, "symbol": event.symbol,
            "step": "EX", "event_type": event.event_type.value,
            "old_shares": portfolio.entitlements[event.event_id],
            "new_shares": portfolio.entitlements[event.event_id], "cash_amount": amount,
            "adjusted_pending_orders": 0, "source": event.source, "source_hash": event.source_hash,
        })

    def _pay_receivable(self, event, portfolio, event_log, applied, current_date) -> None:
        if event.event_type is not CorporateActionType.CASH_DISTRIBUTION:
            return
        self._claim_event_step(event, "PAY", applied)
        amount = portfolio.pay_receivable(event)
        event_log.append({
            "date": current_date, "event_id": event.event_id, "symbol": event.symbol,
            "step": "PAY", "event_type": event.event_type.value,
            "old_shares": portfolio.shares(event.symbol), "new_shares": portfolio.shares(event.symbol),
            "cash_amount": amount, "adjusted_pending_orders": 0,
            "source": event.source, "source_hash": event.source_hash,
        })

    @staticmethod
    def _claim_event_step(
        event: CorporateActionEvent, step: str, applied: set[tuple[str, str]]
    ) -> None:
        key = (event.event_id, step)
        if key in applied:
            raise ValueError(f"duplicate corporate-action execution: {event.event_id}/{step}")
        applied.add(key)

    def _execute_order(
        self,
        order: Order,
        current_ts: pd.Timestamp,
        day: pd.DataFrame,
        portfolio: Portfolio,
        broker: Broker,
        fills: list,
        diagnostics: list[dict],
    ) -> bool:
        if order.status not in {OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED}:
            diagnostics.append(
                self._execution_record(order, current_ts, 0, None, "SKIPPED_TERMINAL_ORDER")
            )
            return False
        if order.symbol not in day.index or pd.isna(day.loc[order.symbol, "raw_open"]):
            order.reject("NO_OPEN_ON_ELIGIBLE_DATE")
            diagnostics.append(self._execution_record(order, current_ts, 0, 0, "NO_OPEN_ON_ELIGIBLE_DATE"))
            return False

        row = day.loc[order.symbol]
        capacity = self.execution_policy.capacity(row.get("lagged_average_volume"))
        requested = order.remaining_quantity
        executable = requested if capacity is None else min(requested, capacity)
        if executable < requested:
            policy = self.execution_policy.partial_fill_policy
            if policy is PartialFillPolicy.REJECT or executable <= 0:
                order.reject("INSUFFICIENT_LAGGED_CAPACITY")
                diagnostics.append(self._execution_record(order, current_ts, requested, capacity, order.terminal_reason))
                return False
        if executable <= 0:
            order.reject("ZERO_EXECUTABLE_QUANTITY")
            return False

        participation = 0.0
        lagged_adv = row.get("lagged_average_volume")
        if lagged_adv is not None and not pd.isna(lagged_adv) and float(lagged_adv) > 0:
            participation = executable / float(lagged_adv)
        fill = broker.quote(
            order, current_ts.date(), float(row["raw_open"]), executable,
            participation_rate=participation,
        )
        try:
            portfolio.apply_fill(fill)
        except ValueError as exc:
            reason = "INSUFFICIENT_CASH" if order.side is OrderSide.BUY else "INSUFFICIENT_POSITION"
            order.reject(reason)
            diagnostics.append(self._execution_record(order, current_ts, requested, capacity, f"{reason}: {exc}"))
            return False

        order.register_fill(executable)
        fills.append(fill)
        diagnostics.append(self._execution_record(order, current_ts, requested, capacity, "FILLED"))
        if order.remaining_quantity == 0:
            return False
        if self.execution_policy.partial_fill_policy is PartialFillPolicy.CARRY_FORWARD:
            return True
        order.cancel_remaining("CAPACITY_PARTIAL_CANCEL")
        return False

    @staticmethod
    def _execution_record(order, current_ts, requested, capacity, outcome) -> dict:
        return {
            "date": current_ts, "order_id": order.order_id, "symbol": order.symbol,
            "side": order.side.value, "requested_quantity": requested,
            "capacity": capacity, "filled_quantity": order.filled_quantity,
            "remaining_quantity": order.remaining_quantity, "outcome": outcome,
        }

    @staticmethod
    def _cancel_superseded_orders(
        symbol: str, decision_date: date, pending: dict[pd.Timestamp, list[Order]]
    ) -> None:
        for values in pending.values():
            for order in values:
                if (
                    order.symbol == symbol
                    and order.remaining_quantity > 0
                    and order.created_date < decision_date
                ):
                    order.cancel_remaining("SUPERSEDED_BY_NEW_TARGET")

    def _order_from_signal(
        self, signal: Signal, portfolio: Portfolio, day: pd.DataFrame, last_close_prices: dict[str, float]
    ) -> Order | None:
        if signal.action is SignalAction.HOLD:
            return None
        if signal.symbol not in day.index and signal.symbol not in last_close_prices:
            if signal.target_weight == 0.0 and portfolio.shares(signal.symbol) == 0:
                return None
            raise ValueError(f"signal symbol missing on signal date: {signal.symbol}")
        close = (
            float(day.loc[signal.symbol, "raw_close"])
            if signal.symbol in day.index else last_close_prices[signal.symbol]
        )
        current_shares = portfolio.shares(signal.symbol)
        target_value = portfolio.total_asset * signal.target_weight
        if signal.action is SignalAction.BUY:
            estimated_price = self.cost_model.execution_price(close, OrderSide.BUY)
            gross_per_share = estimated_price * (1.0 + self.config.commission_rate)
            target_shares = self.execution_policy.round_lot(int(target_value // gross_per_share))
            quantity = self.execution_policy.round_lot(target_shares - current_shares)
            side = OrderSide.BUY
        else:
            target_shares = self.execution_policy.round_lot(int(target_value // close))
            quantity = current_shares - target_shares
            if target_shares > 0:
                quantity = self.execution_policy.round_lot(quantity)
            side = OrderSide.SELL
        if quantity <= 0:
            return None
        self._order_counter += 1
        return Order(
            signal.symbol, side, quantity, signal.date,
            order_id=f"O{self._order_counter:06d}",
        )

    def _validate_panel(self, panel: pd.DataFrame) -> pd.DataFrame:
        required = {"date", "symbol", "raw_open", "raw_close"}
        missing = required.difference(panel.columns)
        if missing:
            raise ValueError(f"panel missing account-backtest columns: {sorted(missing)}")
        out = panel.copy()
        out["date"] = pd.to_datetime(out["date"])
        if out["date"].isna().any() or out["symbol"].isna().any():
            raise ValueError("date and symbol must be non-null")
        out["symbol"] = out["symbol"].astype(str)
        if out["symbol"].str.strip().eq("").any():
            raise ValueError("symbol must be non-empty")
        if out.duplicated(["date", "symbol"]).any():
            raise ValueError("duplicate date-symbol rows in account-backtest panel")
        out["raw_open"] = pd.to_numeric(out["raw_open"], errors="coerce")
        out["raw_close"] = pd.to_numeric(out["raw_close"], errors="coerce")
        if not np.isfinite(out["raw_close"]).all() or (out["raw_close"] <= 0).any():
            raise ValueError("raw_close must be positive and non-null")
        if not np.isfinite(out["raw_open"].dropna()).all() or (out["raw_open"].dropna() <= 0).any():
            raise ValueError("available raw_open values must be positive")
        if self.config.apply_corporate_actions:
            if "adj_factor" not in out.columns:
                raise ValueError("adj_factor is required when corporate actions are enabled")
            out["adj_factor"] = pd.to_numeric(out["adj_factor"], errors="coerce")
            if not np.isfinite(out["adj_factor"]).all() or (out["adj_factor"] <= 0).any():
                raise ValueError("adj_factor must be positive when corporate actions are enabled")
        return out.sort_values(["date", "symbol"]).reset_index(drop=True)

    def _build_result(
        self, history, fills, orders, positions, cash, receivables, events, diagnostics
    ) -> AccountBacktestResult:
        history_frame = pd.DataFrame(history)
        trades_frame = pd.DataFrame([{
            "trade_id": fill.trade_id, "order_id": fill.order_id, "symbol": fill.symbol,
            "date": fill.fill_date, "side": fill.side.value, "quantity": fill.quantity,
            "price": fill.fill_price, "reference_raw_open": fill.reference_price,
            "notional": fill.notional, "commission": fill.commission,
            "exchange_fee": fill.exchange_fee, "transfer_fee": fill.transfer_fee,
            "stamp_duty": fill.stamp_duty, "other_fee": fill.other_fee,
            "slippage": fill.slippage, "total_fees": fill.total_fees,
            "total_cost": fill.total_cost,
        } for fill in fills])
        orders_frame = pd.DataFrame([{
            "order_id": order.order_id, "symbol": order.symbol, "side": order.side.value,
            "quantity": order.quantity, "original_quantity": order.original_quantity,
            "filled_quantity": order.filled_quantity, "remaining_quantity": order.remaining_quantity,
            "cancelled_quantity": order.cancelled_quantity, "created_date": order.created_date,
            "eligible_date": order.eligible_date, "status": order.status.value,
            "rejection_reason": order.rejection_reason, "terminal_reason": order.terminal_reason,
        } for order in orders])
        fee_columns = [
            "trade_id", "order_id", "date", "symbol", "commission", "exchange_fee",
            "transfer_fee", "stamp_duty", "other_fee", "estimated_slippage_cost", "assumption_status",
        ]
        fee_frame = pd.DataFrame([{
            "trade_id": fill.trade_id, "order_id": fill.order_id, "date": fill.fill_date,
            "symbol": fill.symbol, "commission": fill.commission,
            "exchange_fee": fill.exchange_fee, "transfer_fee": fill.transfer_fee,
            "stamp_duty": fill.stamp_duty, "other_fee": fill.other_fee,
            "estimated_slippage_cost": fill.estimated_slippage_cost,
            "assumption_status": self.config.cost_schedule.assumption_status,
        } for fill in fills], columns=fee_columns)
        event_frame = pd.DataFrame(events)
        return AccountBacktestResult(
            portfolio_history=history_frame,
            trades=trades_frame,
            orders=orders_frame,
            metrics=account_performance_metrics(
                history_frame, trades_frame, self.config.periods_per_year
            ),
            positions_daily=pd.DataFrame(
                positions, columns=["date", "symbol", "shares", "avg_cost", "market_value", "weight"]
            ),
            cash_ledger=pd.DataFrame(
                cash, columns=["date", "cash", "receivables", "total_asset"]
            ),
            corporate_actions=event_frame,
            receivables=pd.DataFrame(receivables, columns=["date", "event_id", "amount"]),
            event_log=event_frame,
            fee_ledger=fee_frame,
            execution_diagnostics=pd.DataFrame(diagnostics),
        )


def run_factor_backtest(
    panel: pd.DataFrame,
    factor_col: str,
    forward_return_col: str,
    mode: str = "long_only",
    quantile: float = 0.2,
    transaction_cost_bps: float = 0.0,
    holding_period: int | None = None,
    rebalance_every: int | None = None,
) -> dict[str, pd.DataFrame | dict[str, float]]:
    """Run a factor-sorted non-overlapping holding-period backtest."""

    if mode == "long_only":
        weights = build_top_quantile_weights(panel, factor_col=factor_col, top_quantile=quantile)
    elif mode == "long_short":
        weights = build_long_short_quantile_weights(panel, factor_col=factor_col, quantile=quantile)
    else:
        raise ValueError("mode must be either 'long_only' or 'long_short'")

    horizon = holding_period or infer_forward_return_horizon(forward_return_col)
    returns = compute_holding_period_portfolio_returns(
        weights=weights,
        returns=panel[["date", "symbol", forward_return_col]].dropna(),
        return_col=forward_return_col,
        holding_period=horizon,
        rebalance_every=rebalance_every,
        transaction_cost_bps=transaction_cost_bps,
    )
    return {
        "weights": weights,
        "returns": returns,
        "summary": performance_summary(returns, return_col="net_return", periods_per_year=252 / horizon),
    }
