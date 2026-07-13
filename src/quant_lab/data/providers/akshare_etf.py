from __future__ import annotations

import logging
import time
from typing import Any, Callable

import pandas as pd

from quant_lab.data.providers.base import (
    MarketDataError,
    MarketDataProvider,
    MarketDataRequest,
    SourceBarsResponse,
)
from quant_lab.data.validation import validate_price_panel


LOGGER = logging.getLogger(__name__)

AKSHARE_ETF_COLUMN_MAP = {
    "\u65e5\u671f": "date",
    "\u5f00\u76d8": "open",
    "\u6700\u9ad8": "high",
    "\u6700\u4f4e": "low",
    "\u6536\u76d8": "close",
    "\u6210\u4ea4\u91cf": "volume",
    "\u6210\u4ea4\u989d": "amount",
}


class AkShareEtfProvider(MarketDataProvider):
    """Fetch source-native A-share ETF daily bars through AKShare."""

    name = "akshare_etf"

    def __init__(
        self,
        client: Any | None = None,
        *,
        max_attempts: int = 3,
        initial_backoff: float = 1.0,
        backoff_multiplier: float = 2.0,
        max_backoff: float = 8.0,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self._client = client
        self.max_attempts = max_attempts
        self.initial_backoff = initial_backoff
        self.backoff_multiplier = backoff_multiplier
        self.max_backoff = max_backoff
        self._sleeper = sleeper

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise MarketDataError(
                    "AKShare is not installed. Install the data extras with: "
                    'python -m pip install -e ".[data]"'
                ) from exc
            self._client = ak
        return self._client

    @property
    def version(self) -> str:
        return str(getattr(self.client, "__version__", "unknown"))

    def fetch_source_bars(
        self, request: MarketDataRequest, symbol: str, adjustment: str
    ) -> SourceBarsResponse:
        if symbol not in request.symbols:
            raise ValueError(f"symbol={symbol} is not in the validated request")
        if adjustment not in {"none", "qfq", "hfq"}:
            raise ValueError("adjustment must be one of: none, qfq, hfq")

        source_adjustment = "" if adjustment == "none" else adjustment
        kwargs = {
            "symbol": symbol,
            "period": request.frequency,
            "start_date": request.start_date.replace("-", ""),
            "end_date": request.end_date.replace("-", ""),
            "adjust": source_adjustment,
        }
        delay = self.initial_backoff
        for attempt in range(1, self.max_attempts + 1):
            try:
                LOGGER.info(
                    "AKShare ETF request symbol=%s adjustment=%s attempt=%s/%s",
                    symbol,
                    adjustment,
                    attempt,
                    self.max_attempts,
                )
                frame = self.client.fund_etf_hist_em(**kwargs)
                if frame is None or frame.empty:
                    raise MarketDataError(
                        f"AKShare returned no ETF bars for symbol={symbol}, "
                        f"adjustment={adjustment}, range={request.start_date}..{request.end_date}"
                    )
                return SourceBarsResponse(symbol, adjustment, frame.copy(deep=True), attempt)
            except Exception as exc:
                if isinstance(exc, MarketDataError) or not _is_transient_error(exc):
                    raise MarketDataError(
                        f"AKShare ETF download failed for symbol={symbol}, adjustment={adjustment}: {exc}"
                    ) from exc
                if attempt >= self.max_attempts:
                    raise MarketDataError(
                        f"AKShare ETF download exhausted {self.max_attempts} attempts for "
                        f"symbol={symbol}, adjustment={adjustment}: {exc}"
                    ) from exc
                wait = min(delay, self.max_backoff)
                LOGGER.warning(
                    "Transient AKShare failure symbol=%s adjustment=%s attempt=%s; retrying in %.3fs: %s",
                    symbol,
                    adjustment,
                    attempt,
                    wait,
                    exc,
                )
                self._sleeper(wait)
                delay *= self.backoff_multiplier
        raise AssertionError("retry loop terminated unexpectedly")

    def fetch_bars(self, request: MarketDataRequest) -> pd.DataFrame:
        """Return the legacy panel while preserving raw execution-price semantics."""

        frames: list[pd.DataFrame] = []
        for symbol in request.symbols:
            raw = self.fetch_source_bars(request, symbol, "none").frame
            adjusted = raw if request.adjustment == "none" else self.fetch_source_bars(
                request, symbol, request.adjustment
            ).frame
            raw_out = _select_source_columns(raw, symbol).rename(
                columns={"open": "open", "high": "high", "low": "low", "close": "close"}
            )
            adjusted_out = _select_source_columns(adjusted, symbol)[["date", "symbol", "close"]].rename(
                columns={"close": "adj_close"}
            )
            frames.append(raw_out.merge(adjusted_out, on=["date", "symbol"], validate="one_to_one"))

        panel = pd.concat(frames, ignore_index=True)
        panel = panel[["date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "amount"]]
        panel = panel.sort_values(["date", "symbol"]).reset_index(drop=True)
        validate_price_panel(panel)
        return panel


def _select_source_columns(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
    missing = [column for column in AKSHARE_ETF_COLUMN_MAP if column not in frame.columns]
    if missing:
        raise MarketDataError(f"AKShare ETF response missing columns: {missing}")
    out = frame.rename(columns=AKSHARE_ETF_COLUMN_MAP)[list(AKSHARE_ETF_COLUMN_MAP.values())].copy()
    out["date"] = pd.to_datetime(out["date"], errors="raise")
    out["symbol"] = str(symbol)
    for column in ["open", "high", "low", "close", "volume", "amount"]:
        out[column] = pd.to_numeric(out[column], errors="raise")
    return out[["date", "symbol", "open", "high", "low", "close", "volume", "amount"]]


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    markers = ("timeout", "connection", "proxy", "remote", "ssl", "temporar", "reset", "unavailable")
    return any(marker in name or marker in message for marker in markers)
