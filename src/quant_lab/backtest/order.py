from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


@dataclass
class Order:
    """Integer-share order created on a signal date."""

    symbol: str
    side: OrderSide
    quantity: int
    created_date: date
    order_id: str | None = None
    eligible_date: date | None = None
    status: OrderStatus = OrderStatus.PENDING
    rejection_reason: str | None = None
    original_quantity: int = 0
    filled_quantity: int = 0
    remaining_quantity: int = 0
    cancelled_quantity: int = 0
    terminal_reason: str | None = None

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError("order quantity must be positive")
        if self.original_quantity == 0:
            self.original_quantity = self.quantity
        if self.remaining_quantity == 0 and self.filled_quantity == 0 and self.cancelled_quantity == 0:
            self.remaining_quantity = self.quantity

    def reject(self, reason: str) -> None:
        self.status = OrderStatus.REJECTED
        self.rejection_reason = reason
        self.terminal_reason = reason

    def register_fill(self, quantity: int) -> None:
        if quantity <= 0 or quantity > self.remaining_quantity:
            raise ValueError("invalid order fill quantity")
        self.filled_quantity += quantity
        self.remaining_quantity -= quantity
        self.status = OrderStatus.FILLED if self.remaining_quantity == 0 else OrderStatus.PARTIALLY_FILLED

    def cancel_remaining(self, reason: str, *, expired: bool = False) -> None:
        self.cancelled_quantity += self.remaining_quantity
        self.remaining_quantity = 0
        self.status = OrderStatus.EXPIRED if expired else OrderStatus.CANCELLED
        self.terminal_reason = reason

    def adjust_remaining(self, quantity: int) -> None:
        if quantity < 0:
            raise ValueError("adjusted remaining quantity must be non-negative")
        self.remaining_quantity = quantity
