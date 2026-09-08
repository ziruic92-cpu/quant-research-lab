from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from quant_lab.backtest.costs import CostSchedule
from quant_lab.backtest.execution import ExecutionPolicy, PartialFillPolicy


@dataclass(frozen=True)
class AccountBacktestConfig:
    initial_cash: float
    commission_rate: float
    slippage_bps: float
    benchmark: str
    execution_rule: str
    periods_per_year: int = 252
    apply_corporate_actions: bool = False
    minimum_commission_per_order: float = 0.0
    exchange_fee_rate: float = 0.0
    transfer_fee_rate: float = 0.0
    stamp_duty_rate_buy: float = 0.0
    stamp_duty_rate_sell: float = 0.0
    other_fee_rate: float = 0.0
    slippage_bps_buy: float | None = None
    slippage_bps_sell: float | None = None
    liquidity_penalty_bps: float = 0.0
    lot_size: int = 1
    max_volume_participation: float | None = None
    partial_fill_policy: str = "reject"
    liquidity_lookback: int = 20
    engine_version: str = "1.0.0-legacy-compatible"

    def __post_init__(self) -> None:
        if not math.isfinite(self.initial_cash) or self.initial_cash <= 0:
            raise ValueError("initial_cash must be positive")
        if self.commission_rate < 0 or self.slippage_bps < 0:
            raise ValueError("cost parameters must be non-negative")
        if self.execution_rule != "t_plus_1_raw_open":
            raise ValueError("execution_rule must be t_plus_1_raw_open")
        ExecutionPolicy(
            lot_size=self.lot_size,
            max_volume_participation=self.max_volume_participation,
            partial_fill_policy=PartialFillPolicy(self.partial_fill_policy),
            liquidity_lookback=self.liquidity_lookback,
        )

    @property
    def cost_schedule(self) -> CostSchedule:
        return CostSchedule(
            commission_rate=self.commission_rate,
            minimum_commission_per_order=self.minimum_commission_per_order,
            exchange_fee_rate=self.exchange_fee_rate,
            transfer_fee_rate=self.transfer_fee_rate,
            stamp_duty_rate_buy=self.stamp_duty_rate_buy,
            stamp_duty_rate_sell=self.stamp_duty_rate_sell,
            other_fee_rate=self.other_fee_rate,
            slippage_bps_buy=self.slippage_bps if self.slippage_bps_buy is None else self.slippage_bps_buy,
            slippage_bps_sell=self.slippage_bps if self.slippage_bps_sell is None else self.slippage_bps_sell,
            liquidity_penalty_bps=self.liquidity_penalty_bps,
            max_volume_participation=self.max_volume_participation,
        )

    @property
    def execution_policy(self) -> ExecutionPolicy:
        return ExecutionPolicy(
            lot_size=self.lot_size,
            max_volume_participation=self.max_volume_participation,
            partial_fill_policy=PartialFillPolicy(self.partial_fill_policy),
            liquidity_lookback=self.liquidity_lookback,
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "AccountBacktestConfig":
        """Load JSON-compatible YAML without adding a YAML dependency."""

        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**payload)
