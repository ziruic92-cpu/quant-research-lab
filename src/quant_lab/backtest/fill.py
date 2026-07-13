from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from quant_lab.backtest.order import OrderSide


@dataclass(frozen=True)
class Fill:
    """Executed order with explicit monetary costs."""

    trade_id: str
    symbol: str
    fill_date: date
    side: OrderSide
    fill_price: float
    quantity: int
    commission: float
    slippage: float
    reference_price: float
    order_id: str | None = None
    exchange_fee: float = 0.0
    transfer_fee: float = 0.0
    stamp_duty: float = 0.0
    other_fee: float = 0.0

    @property
    def notional(self) -> float:
        return self.fill_price * self.quantity

    @property
    def total_cost(self) -> float:
        return self.total_fees + self.slippage

    @property
    def total_fees(self) -> float:
        return self.commission + self.exchange_fee + self.transfer_fee + self.stamp_duty + self.other_fee

    @property
    def estimated_slippage_cost(self) -> float:
        return self.slippage
