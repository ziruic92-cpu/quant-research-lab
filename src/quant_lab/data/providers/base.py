from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd


class MarketDataError(RuntimeError):
    """Raised when a market data provider cannot satisfy a request."""


@dataclass(frozen=True)
class SourceBarsResponse:
    """One source-native response plus request metadata; frame columns are untouched."""

    symbol: str
    adjustment: str
    frame: pd.DataFrame
    attempts: int


@dataclass(frozen=True)
class MarketDataRequest:
    """A reproducible request for daily market bars."""

    symbols: tuple[str, ...]
    start_date: str
    end_date: str
    asset_type: str = "etf"
    market: str = "CN"
    frequency: str = "daily"
    adjustment: str = "qfq"

    def __post_init__(self) -> None:
        normalized_symbols = tuple(str(symbol).strip() for symbol in self.symbols)
        if not normalized_symbols or any(not symbol for symbol in normalized_symbols):
            raise ValueError("symbols must contain at least one non-empty symbol")
        if len(set(normalized_symbols)) != len(normalized_symbols):
            raise ValueError("symbols must not contain duplicates")
        object.__setattr__(self, "symbols", normalized_symbols)

        start = pd.Timestamp(self.start_date).normalize()
        end = pd.Timestamp(self.end_date).normalize()
        if start > end:
            raise ValueError("start_date must be on or before end_date")
        object.__setattr__(self, "start_date", start.date().isoformat())
        object.__setattr__(self, "end_date", end.date().isoformat())

        if self.asset_type != "etf":
            raise ValueError("V1 currently supports asset_type='etf' only")
        if self.market != "CN":
            raise ValueError("V1 currently supports market='CN' only")
        if self.frequency != "daily":
            raise ValueError("V1 currently supports frequency='daily' only")
        if self.adjustment not in {"none", "qfq", "hfq"}:
            raise ValueError("adjustment must be one of: none, qfq, hfq")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MarketDataProvider(ABC):
    """Interface implemented by real and test market data sources."""

    name: str

    @property
    def version(self) -> str:
        return "unknown"

    @abstractmethod
    def fetch_bars(self, request: MarketDataRequest) -> pd.DataFrame:
        """Compatibility entry point returning the legacy price-panel schema."""

    def fetch_source_bars(self, request: MarketDataRequest, symbol: str, adjustment: str) -> SourceBarsResponse:
        raise NotImplementedError(f"{type(self).__name__} does not expose source-native bars")
