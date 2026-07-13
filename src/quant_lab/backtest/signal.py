from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass(frozen=True)
class Signal:
    """Trading intent produced after a trading day's close."""

    date: date
    symbol: str
    target_weight: float
    action: SignalAction

    def __post_init__(self) -> None:
        if not 0.0 <= self.target_weight <= 1.0:
            raise ValueError("target_weight must be between 0 and 1")
        if not self.symbol:
            raise ValueError("symbol must be non-empty")
