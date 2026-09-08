from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Callable

import pandas as pd

from quant_lab.data.providers.base import MarketDataError, MarketDataProvider, MarketDataRequest
from quant_lab.data.symbols import SymbolMapper


class MissingCredentialError(MarketDataError):
    """Raised before network access when TUSHARE_TOKEN is unavailable."""


@dataclass(frozen=True)
class TushareSourceResponse:
    interface: str
    symbol: str
    provider_symbol: str
    frame: pd.DataFrame
    attempts: int
    segments: tuple[dict[str, Any], ...] = ()


class TushareETFProvider(MarketDataProvider):
    """Primary source for source-native ETF daily bars, factors, and calendar."""

    name = "tushare"
    role = "primary"

    def __init__(self, client: Any | None = None, *, token_env_var: str = "TUSHARE_TOKEN", max_attempts: int = 3,
                 sleeper: Callable[[float], None] = time.sleep,
                 limit_warning_thresholds: dict[str, int] | None = None,
                 minimum_interval_seconds: float = 0.0, timeout_seconds: int = 30) -> None:
        if max_attempts < 1 or minimum_interval_seconds < 0 or timeout_seconds <= 0:
            raise ValueError("invalid retry, pacing or timeout configuration")
        self._client = client
        self.token_env_var = token_env_var
        self.max_attempts = max_attempts
        self._sleeper = sleeper
        self.minimum_interval_seconds = minimum_interval_seconds
        self.timeout_seconds = timeout_seconds
        self.limit_warning_thresholds = limit_warning_thresholds or {"fund_daily": 6000, "fund_adj": 2000}

    @property
    def client(self) -> Any:
        if self._client is None:
            token = os.environ.get(self.token_env_var)
            if not token:
                raise MissingCredentialError("Tushare credential is missing; set TUSHARE_TOKEN in the environment")
            import tushare as ts
            self._client = ts.pro_api(token, timeout=self.timeout_seconds)
        return self._client

    @property
    def version(self) -> str:
        try:
            import tushare
            return tushare.__version__
        except ImportError:
            return "unavailable"

    def fetch_source(self, request: MarketDataRequest, symbol: str, interface: str) -> TushareSourceResponse:
        provider_symbol = SymbolMapper.to_tushare(symbol)
        if interface not in {"fund_daily", "fund_adj"}:
            raise ValueError(f"unsupported Tushare interface={interface}")
        kwargs = {"ts_code": provider_symbol, "start_date": request.start_date.replace("-", ""),
                  "end_date": request.end_date.replace("-", "")}
        frame, attempts = self._call(interface, kwargs)
        self._validate_source(frame, interface, provider_symbol)
        return TushareSourceResponse(interface, symbol, provider_symbol, frame.copy(deep=True), attempts)

    def fetch_source_chunked(
        self,
        request: MarketDataRequest,
        symbol: str,
        interface: str,
        *,
        chunk_years: int = 1,
    ) -> TushareSourceResponse:
        """Fetch non-overlapping calendar-year chunks with per-chunk diagnostics."""

        if interface not in {"fund_daily", "fund_adj"}:
            raise ValueError(f"unsupported chunked Tushare interface={interface}")
        if chunk_years <= 0:
            raise ValueError("chunk_years must be positive")
        provider_symbol = SymbolMapper.to_tushare(symbol)
        frames, segments = [], []
        total_attempts = 0
        warning_limit = self.limit_warning_thresholds[interface]
        for start, end in _calendar_year_chunks(request.start_date, request.end_date, chunk_years):
            kwargs = {
                "ts_code": provider_symbol,
                "start_date": start.strftime("%Y%m%d"),
                "end_date": end.strftime("%Y%m%d"),
            }
            frame, attempts = self._call(interface, kwargs, allow_empty=True)
            total_attempts += attempts
            if not frame.empty:
                self._validate_source(frame, interface, provider_symbol)
                frames.append(frame.copy(deep=True))
            rows = len(frame)
            segments.append(
                {
                    "start_date": start.date().isoformat(),
                    "end_date": end.date().isoformat(),
                    "attempts": attempts,
                    "rows": rows,
                    "min_date": str(frame["trade_date"].astype(str).min()) if rows else None,
                    "max_date": str(frame["trade_date"].astype(str).max()) if rows else None,
                    "warning_limit": warning_limit,
                    "limit_warning": rows >= warning_limit,
                    "offset": None,
                }
            )
        if not frames:
            raise MarketDataError(f"Tushare {interface} returned no data for all chunks: {provider_symbol}")
        combined = pd.concat(frames, ignore_index=True)
        duplicate = combined.duplicated(["ts_code", "trade_date"], keep=False)
        if duplicate.any():
            examples = combined.loc[duplicate, ["ts_code", "trade_date"]].head().to_dict("records")
            raise MarketDataError(f"chunked {interface} contains duplicate boundaries: {examples}")
        combined = combined.sort_values(["ts_code", "trade_date"], ascending=[True, False]).reset_index(drop=True)
        self._validate_source(combined, interface, provider_symbol)
        return TushareSourceResponse(
            interface, symbol, provider_symbol, combined, total_attempts, tuple(segments)
        )

    def fetch_calendar(self, request: MarketDataRequest) -> TushareSourceResponse:
        kwargs = {"exchange": "SSE", "start_date": request.start_date.replace("-", ""),
                  "end_date": request.end_date.replace("-", "")}
        frame, attempts = self._call("trade_cal", kwargs)
        self._validate_source(frame, "trade_cal", "SSE")
        return TushareSourceResponse("trade_cal", "SSE", "SSE", frame.copy(deep=True), attempts)

    def _call(self, interface: str, kwargs: dict[str, Any], *, allow_empty: bool = False) -> tuple[pd.DataFrame, int]:
        for attempt in range(1, self.max_attempts + 1):
            try:
                if self.minimum_interval_seconds:
                    self._sleeper(self.minimum_interval_seconds)
                frame = getattr(self.client, interface)(**kwargs)
                if frame is None or (frame.empty and not allow_empty):
                    raise MarketDataError(f"Tushare {interface} returned no data")
                return frame, attempt
            except MarketDataError:
                raise
            except Exception as exc:
                if attempt == self.max_attempts:
                    raise MarketDataError(f"Tushare {interface} failed after {attempt} attempts: {exc}") from exc
                self._sleeper(float(2 ** (attempt - 1)))
        raise AssertionError("unreachable")

    @staticmethod
    def _validate_source(frame: pd.DataFrame, interface: str, provider_symbol: str) -> None:
        required = {"fund_daily": {"ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"},
                    "fund_adj": {"ts_code", "trade_date", "adj_factor"},
                    "trade_cal": {"exchange", "cal_date", "is_open"}}[interface]
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise MarketDataError(f"Tushare {interface} missing columns: {missing}")
        identity_col = "exchange" if interface == "trade_cal" else "ts_code"
        if frame.empty or not frame[identity_col].eq(provider_symbol).all():
            raise MarketDataError(f"Tushare {interface} has empty or unexpected source identity")
        date_col = "cal_date" if interface == "trade_cal" else "trade_date"
        parsed = pd.to_datetime(frame[date_col].astype(str), format="%Y%m%d", errors="coerce")
        if parsed.isna().any():
            raise MarketDataError(f"Tushare {interface} contains invalid dates")
        if frame[date_col].astype(str).duplicated().any():
            raise MarketDataError(f"Tushare {interface} contains duplicate dates for {provider_symbol}")

    def fetch_bars(self, request: MarketDataRequest) -> pd.DataFrame:
        from quant_lab.data.tushare_normalization import TushareETFNormalizer
        frames = []
        for symbol in request.symbols:
            daily = self.fetch_source(request, symbol, "fund_daily")
            adj = self.fetch_source(request, symbol, "fund_adj")
            frames.append(TushareETFNormalizer().normalize_symbol(daily, adj, "3.0").panel)
        panel = pd.concat(frames, ignore_index=True)
        return panel.rename(columns={"raw_open": "open", "raw_high": "high", "raw_low": "low",
                                     "raw_close": "close"})


def _calendar_year_chunks(start_date: str, end_date: str, chunk_years: int) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    start, final = pd.Timestamp(start_date).normalize(), pd.Timestamp(end_date).normalize()
    chunks = []
    current = start
    while current <= final:
        chunk_end = min(pd.Timestamp(year=current.year + chunk_years - 1, month=12, day=31), final)
        chunks.append((current, chunk_end))
        current = chunk_end + pd.Timedelta(days=1)
    return chunks
