from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class TargetPortfolio:
    decision_date: pd.Timestamp
    weights: dict[str, float]

    def __post_init__(self) -> None:
        if any(weight < 0 for weight in self.weights.values()):
            raise ValueError("target weights cannot be negative")
        if sum(self.weights.values()) > 1.0 + 1e-12:
            raise ValueError("target asset weights cannot exceed one")
