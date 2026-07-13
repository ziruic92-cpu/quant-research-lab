from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from quant_lab.data.providers.base import MarketDataRequest


@dataclass(frozen=True)
class RetryConfig:
    """Bounded retry and exponential-backoff settings."""
    max_attempts: int = 3
    initial_backoff: float = 1.0
    backoff_multiplier: float = 2.0
    max_backoff: float = 8.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("retry.max_attempts must be >= 1")
        if min(self.initial_backoff, self.backoff_multiplier, self.max_backoff) < 0:
            raise ValueError("retry backoff values must be non-negative")


@dataclass(frozen=True)
class PathConfig:
    """Storage roots resolved relative to the project root."""
    raw_root: str = "data/raw/akshare/etf_daily"
    processed_root: str = "data/processed/etf_daily"
    run_root: str = "data/runs/etf_daily"
    tmp_root: str = "data/tmp"


@dataclass(frozen=True)
class CalendarConfig:
    """Trading-calendar provider and failure policy."""
    provider: str = "akshare_sina"
    strict: bool = True


@dataclass(frozen=True)
class QualityConfig:
    """Configurable warning and error thresholds for the data gate."""
    missing_trading_dates_are_errors: bool = True
    zero_volume_is_warning: bool = True


@dataclass(frozen=True)
class ETFDataConfig:
    """Validated, fully resolved configuration for one ETF dataset build."""
    provider: str
    symbols: tuple[str, ...]
    start_date: str
    end_date: str
    adjust: str = "qfq"
    schema_version: str = "2.0"
    output_format: str = "csv"
    signal_price_basis: str = "adjusted_close"
    execution_price_basis: str = "unadjusted_next_open"
    corporate_action_policy: str = (
        "Adjusted prices are research series only; executions use unadjusted market prices. "
        "No independent corporate-action engine or official adjustment factor is provided in Phase 1B."
    )
    paths: PathConfig = field(default_factory=PathConfig)
    retry: RetryConfig = field(default_factory=RetryConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    quality: QualityConfig = field(default_factory=QualityConfig)

    def __post_init__(self) -> None:
        if self.provider != "akshare_etf":
            raise ValueError("Phase 1B supports provider='akshare_etf' only")
        if self.adjust not in {"none", "qfq", "hfq"}:
            raise ValueError("adjust must be one of: none, qfq, hfq")
        if self.output_format != "csv":
            raise ValueError("Phase 1B currently supports output_format='csv' only")
        if not self.schema_version.strip():
            raise ValueError("schema_version must not be empty")
        MarketDataRequest(self.symbols, self.start_date, self.end_date, adjustment=self.adjust)

    @property
    def request(self) -> MarketDataRequest:
        return MarketDataRequest(self.symbols, self.start_date, self.end_date, adjustment=self.adjust)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ETFDataConfig":
        data = dict(value)
        data["symbols"] = tuple(data["symbols"])
        data["paths"] = PathConfig(**data.get("paths", {}))
        data["retry"] = RetryConfig(**data.get("retry", {}))
        data["calendar"] = CalendarConfig(**data.get("calendar", {}))
        data["quality"] = QualityConfig(**data.get("quality", {}))
        return cls(**data)


def load_etf_data_config(path: str | Path) -> ETFDataConfig:
    """Load and validate a Phase 1B JSON configuration file."""
    with Path(path).open("r", encoding="utf-8") as file:
        return ETFDataConfig.from_dict(json.load(file))
