from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CashAccount:
    """Cash ledger that forbids implicit financing."""

    balance: float

    def __post_init__(self) -> None:
        if self.balance < 0:
            raise ValueError("initial cash must be non-negative")

    def debit(self, amount: float) -> None:
        if amount < 0:
            raise ValueError("debit amount must be non-negative")
        if amount > self.balance + 1e-9:
            raise ValueError("insufficient cash")
        self.balance -= amount

    def credit(self, amount: float) -> None:
        if amount < 0:
            raise ValueError("credit amount must be non-negative")
        self.balance += amount
