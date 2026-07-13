from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import pandas as pd


class PartialFillPolicy(str, Enum):
    PARTIAL_CANCEL = "partial_cancel"
    REJECT = "reject"
    CARRY_FORWARD = "carry_forward"


@dataclass(frozen=True)
class ExecutionPolicy:
    lot_size: int = 1
    max_volume_participation: float | None = None
    partial_fill_policy: PartialFillPolicy = PartialFillPolicy.REJECT
    liquidity_lookback: int = 20

    def __post_init__(self) -> None:
        if self.lot_size <= 0 or self.liquidity_lookback <= 0:
            raise ValueError("lot_size and liquidity_lookback must be positive")
        if self.max_volume_participation is not None and not 0 < self.max_volume_participation <= 1:
            raise ValueError("max_volume_participation must be in (0, 1]")

    def round_lot(self, quantity: int) -> int:
        return max(quantity, 0) // self.lot_size * self.lot_size

    def capacity(self, lagged_average_volume: float | None) -> int | None:
        if self.max_volume_participation is None:
            return None
        if lagged_average_volume is None or pd.isna(lagged_average_volume):
            return 0
        raw = math.floor(float(lagged_average_volume) * self.max_volume_participation)
        return self.round_lot(raw)


def add_lagged_liquidity(panel: pd.DataFrame, lookback: int = 20) -> pd.DataFrame:
    """Add ADV known before each session; current-session volume is excluded."""

    out = panel.sort_values(["symbol", "date"]).copy()
    if "volume" not in out.columns:
        out["lagged_average_volume"] = float("nan")
    else:
        out["lagged_average_volume"] = out.groupby("symbol", sort=False)["volume"].transform(
            lambda values: values.rolling(lookback, min_periods=lookback).mean().shift(1)
        )
    return out.sort_values(["date", "symbol"]).reset_index(drop=True)
