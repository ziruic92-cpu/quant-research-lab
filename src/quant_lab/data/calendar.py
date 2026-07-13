from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterable

import pandas as pd


class TradingCalendarError(RuntimeError):
    pass


class TradingCalendar(ABC):
    name: str

    @abstractmethod
    def dates(self, start_date: str, end_date: str) -> pd.DatetimeIndex:
        pass


class StaticTradingCalendar(TradingCalendar):
    """Deterministic calendar used by tests and controlled integrations."""
    name = "static_test_calendar"

    def __init__(self, dates: Iterable[object]) -> None:
        self._dates = pd.DatetimeIndex(pd.to_datetime(list(dates))).normalize().sort_values().unique()

    def dates(self, start_date: str, end_date: str) -> pd.DatetimeIndex:
        return self._dates[(self._dates >= pd.Timestamp(start_date)) & (self._dates <= pd.Timestamp(end_date))]


class AkShareChinaTradingCalendar(TradingCalendar):
    """A-share trading dates fetched from AKShare's Sina calendar adapter."""
    name = "akshare_sina"

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise TradingCalendarError("AKShare is required for the China trading calendar") from exc
            self._client = ak
        return self._client

    def dates(self, start_date: str, end_date: str) -> pd.DatetimeIndex:
        try:
            frame = self.client.tool_trade_date_hist_sina()
        except Exception as exc:
            raise TradingCalendarError(f"failed to fetch China trading calendar: {exc}") from exc
        if frame is None or frame.empty:
            raise TradingCalendarError("China trading calendar response is empty")
        candidates = ["trade_date", "\u4ea4\u6613\u65e5\u671f"]
        column = next((name for name in candidates if name in frame.columns), None)
        if column is None:
            raise TradingCalendarError(f"trading calendar date column not found: {frame.columns.tolist()}")
        values = pd.to_datetime(frame[column], errors="coerce")
        if values.isna().any():
            raise TradingCalendarError("trading calendar contains invalid dates")
        dates = pd.DatetimeIndex(values).normalize().sort_values().unique()
        return dates[(dates >= pd.Timestamp(start_date)) & (dates <= pd.Timestamp(end_date))]
