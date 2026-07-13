from __future__ import annotations

from datetime import date

from quant_lab.backtest.costs import CostModel
from quant_lab.backtest.fill import Fill
from quant_lab.backtest.order import Order, OrderSide, OrderStatus


class Broker:
    """Execute integer-share orders against a supplied raw opening price."""

    def __init__(self, cost_model: CostModel) -> None:
        self.cost_model = cost_model
        self._trade_counter = 0

    def execute(
        self,
        order: Order,
        fill_date: date,
        raw_open: float,
        *,
        available_cash: float,
        available_shares: int,
    ) -> Fill | None:
        """Legacy convenience API; the account engine uses quote plus atomic settlement."""

        if order.status is not OrderStatus.PENDING:
            raise ValueError("only pending orders can be executed")
        fill = self.quote(order, fill_date, raw_open, order.remaining_quantity)
        if order.side is OrderSide.BUY and fill.notional + fill.total_fees > available_cash + 1e-9:
            order.reject("INSUFFICIENT_CASH")
            return None
        if order.side is OrderSide.SELL and fill.quantity > available_shares:
            order.reject("INSUFFICIENT_POSITION")
            return None
        order.register_fill(fill.quantity)
        return fill

    def quote(
        self,
        order: Order,
        fill_date: date,
        raw_open: float,
        quantity: int,
        *,
        participation_rate: float = 0.0,
    ) -> Fill:
        if quantity <= 0 or quantity > order.remaining_quantity:
            raise ValueError("invalid quoted quantity")
        price = self.cost_model.execution_price(raw_open, order.side, participation_rate)
        fees = self.cost_model.fee_breakdown(price, quantity, order.side)
        self._trade_counter += 1
        return Fill(
            trade_id=f"T{self._trade_counter:06d}",
            symbol=order.symbol,
            fill_date=fill_date,
            side=order.side,
            fill_price=price,
            quantity=quantity,
            commission=fees["commission"],
            slippage=self.cost_model.slippage_cost(raw_open, price, quantity),
            reference_price=raw_open,
            order_id=order.order_id,
            exchange_fee=fees["exchange_fee"],
            transfer_fee=fees["transfer_fee"],
            stamp_duty=fees["stamp_duty"],
            other_fee=fees["other_fee"],
        )
