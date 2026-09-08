from __future__ import annotations

from dataclasses import dataclass
import math

import pandas as pd

from quant_lab.backtest.order import OrderSide


@dataclass(frozen=True)
class CostSchedule:
    commission_rate: float = 0.0003
    minimum_commission_per_order: float = 0.0
    exchange_fee_rate: float = 0.0
    transfer_fee_rate: float = 0.0
    stamp_duty_rate_buy: float = 0.0
    stamp_duty_rate_sell: float = 0.0
    other_fee_rate: float = 0.0
    slippage_bps_buy: float = 5.0
    slippage_bps_sell: float = 5.0
    liquidity_penalty_bps: float = 0.0
    max_volume_participation: float | None = None
    assumption_status: str = "RESEARCH_ASSUMPTION"

    def __post_init__(self) -> None:
        values = [
            self.commission_rate, self.minimum_commission_per_order, self.exchange_fee_rate,
            self.transfer_fee_rate, self.stamp_duty_rate_buy, self.stamp_duty_rate_sell,
            self.other_fee_rate, self.slippage_bps_buy, self.slippage_bps_sell,
            self.liquidity_penalty_bps,
        ]
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("cost schedule values must be non-negative")


class CostModel:
    """Pure execution-price and fee calculations; settlement happens elsewhere."""

    def __init__(
        self,
        commission_rate: float = 0.0003,
        slippage_bps: float = 5.0,
        schedule: CostSchedule | None = None,
    ) -> None:
        self.schedule = schedule or CostSchedule(
            commission_rate=commission_rate,
            slippage_bps_buy=slippage_bps,
            slippage_bps_sell=slippage_bps,
        )
        self.commission_rate = self.schedule.commission_rate
        self.slippage_bps = slippage_bps

    def execution_price(self, reference_price: float, side: OrderSide, participation_rate: float = 0.0) -> float:
        if not math.isfinite(reference_price) or reference_price <= 0:
            raise ValueError("reference price must be positive")
        direction = 1.0 if side is OrderSide.BUY else -1.0
        base = self.schedule.slippage_bps_buy if side is OrderSide.BUY else self.schedule.slippage_bps_sell
        penalty = 0.0
        if self.schedule.liquidity_penalty_bps and self.schedule.max_volume_participation:
            scaled = max(participation_rate, 0.0) / self.schedule.max_volume_participation
            penalty = self.schedule.liquidity_penalty_bps * math.sqrt(max(scaled, 0.0))
        price = reference_price * (1.0 + direction * (base + penalty) / 10_000)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("cost model produced invalid execution price")
        return price

    def commission(self, fill_price: float, quantity: int) -> float:
        return max(fill_price * quantity * self.schedule.commission_rate, self.schedule.minimum_commission_per_order)

    def fee_breakdown(self, fill_price: float, quantity: int, side: OrderSide) -> dict[str, float]:
        notional = fill_price * quantity
        stamp_rate = self.schedule.stamp_duty_rate_buy if side is OrderSide.BUY else self.schedule.stamp_duty_rate_sell
        return {
            "commission": max(notional * self.schedule.commission_rate, self.schedule.minimum_commission_per_order),
            "exchange_fee": notional * self.schedule.exchange_fee_rate,
            "transfer_fee": notional * self.schedule.transfer_fee_rate,
            "stamp_duty": notional * stamp_rate,
            "other_fee": notional * self.schedule.other_fee_rate,
        }

    def slippage_cost(self, reference_price: float, fill_price: float, quantity: int) -> float:
        return abs(fill_price - reference_price) * quantity


def calculate_turnover(weights: pd.DataFrame) -> pd.DataFrame:
    """Calculate one-way turnover from a date-symbol-weight table."""

    if weights.empty:
        return pd.DataFrame(columns=["date", "turnover"])
    required = {"date", "symbol", "weight"}
    missing = required.difference(weights.columns)
    if missing:
        raise ValueError(f"weights missing required columns: {sorted(missing)}")

    holdings = (
        weights.pivot_table(index="date", columns="symbol", values="weight", fill_value=0.0)
        .sort_index()
    )
    turnover = holdings.diff().abs().sum(axis=1)
    if not turnover.empty:
        turnover.iloc[0] = holdings.iloc[0].abs().sum()
    return turnover.rename("turnover").reset_index()


def apply_transaction_costs(
    returns: pd.DataFrame,
    turnover: pd.DataFrame,
    transaction_cost_bps: float = 0.0,
    return_col: str = "gross_return",
) -> pd.DataFrame:
    """Subtract turnover-based transaction costs from portfolio returns."""

    if transaction_cost_bps < 0:
        raise ValueError("transaction_cost_bps must be non-negative")
    out = returns.merge(turnover, on="date", how="left")
    out["turnover"] = out["turnover"].fillna(0.0)
    out["transaction_cost"] = out["turnover"] * transaction_cost_bps / 10_000
    out["net_return"] = out[return_col] - out["transaction_cost"]
    return out


def apply_slippage(
    returns: pd.DataFrame,
    turnover: pd.DataFrame,
    slippage_bps: float = 0.0,
    return_col: str = "net_return",
) -> pd.DataFrame:
    """Apply an additional turnover-based slippage drag."""

    if slippage_bps < 0:
        raise ValueError("slippage_bps must be non-negative")
    out = returns.merge(turnover, on="date", how="left", suffixes=("", "_slip"))
    turnover_col = "turnover_slip" if "turnover_slip" in out.columns else "turnover"
    out[turnover_col] = out[turnover_col].fillna(0.0)
    out["slippage"] = out[turnover_col] * slippage_bps / 10_000
    out["net_return_after_slippage"] = out[return_col] - out["slippage"]
    return out
