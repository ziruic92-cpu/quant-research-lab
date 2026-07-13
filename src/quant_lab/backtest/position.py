from __future__ import annotations

from dataclasses import dataclass

from quant_lab.backtest.corporate_actions import adjusted_quantity


@dataclass
class Position:
    """Long-only position with weighted average acquisition cost."""

    symbol: str
    shares: int = 0
    avg_cost: float = 0.0
    market_value: float = 0.0

    def buy(self, quantity: int, price: float) -> None:
        if quantity <= 0 or price <= 0:
            raise ValueError("buy quantity and price must be positive")
        previous_cost = self.avg_cost * self.shares
        self.shares += quantity
        self.avg_cost = (previous_cost + price * quantity) / self.shares

    def sell(self, quantity: int) -> None:
        if quantity <= 0:
            raise ValueError("sell quantity must be positive")
        if quantity > self.shares:
            raise ValueError("sell quantity exceeds position")
        self.shares -= quantity
        if self.shares == 0:
            self.avg_cost = 0.0
            self.market_value = 0.0

    def apply_adjustment_ratio(self, ratio: float, rounding_rule: str = "ROUND") -> tuple[int, int]:
        """Convert shares for a corporate action before the session opens."""

        if ratio <= 0:
            raise ValueError("adjustment ratio must be positive")
        old_shares = self.shares
        if old_shares == 0 or abs(ratio - 1.0) <= 1e-12:
            return old_shares, old_shares
        new_shares = adjusted_quantity(old_shares, ratio, rounding_rule)
        if new_shares <= 0:
            raise ValueError("corporate action eliminated a positive position")
        self.shares = new_shares
        self.avg_cost = self.avg_cost / ratio
        self.market_value = 0.0
        return old_shares, new_shares

    def mark(self, price: float) -> float:
        if price < 0:
            raise ValueError("mark price must be non-negative")
        self.market_value = self.shares * price
        return self.market_value
