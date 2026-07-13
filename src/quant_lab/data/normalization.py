from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pandas as pd

from quant_lab.data.providers.akshare_etf import AKSHARE_ETF_COLUMN_MAP
from quant_lab.data.providers.base import MarketDataError
from quant_lab.data.raw import RawSnapshot
from quant_lab.data.reliability import canonical_json, sha256_bytes


PROCESSED_PRICE_COLUMNS = [
    "date",
    "symbol",
    "raw_open",
    "raw_high",
    "raw_low",
    "raw_close",
    "adj_open",
    "adj_high",
    "adj_low",
    "adj_close",
    "volume",
    "amount",
    "asset_type",
    "market",
    "source",
    "adjust_type",
    "schema_version",
    "raw_snapshot_id",
]


@dataclass(frozen=True)
class NormalizationResult:
    panel: pd.DataFrame
    lineage_rows: list[dict[str, object]]
    warnings: list[str]


class ETFBarNormalizer:
    """Merge unadjusted and adjusted AKShare responses into schema v2."""
    version = "1.0"

    def normalize(
        self,
        snapshots: Iterable[RawSnapshot],
        *,
        adjustment: str,
        schema_version: str,
    ) -> NormalizationResult:
        """Normalize exact source snapshots without mutating their frames."""
        by_key = {(snapshot.symbol, snapshot.adjustment): snapshot for snapshot in snapshots}
        symbols = sorted({symbol for symbol, _ in by_key})
        panels: list[pd.DataFrame] = []
        lineage_rows: list[dict[str, object]] = []
        warnings: list[str] = []
        for symbol in symbols:
            raw_snapshot = by_key.get((symbol, "none"))
            adjusted_snapshot = by_key.get((symbol, adjustment))
            if raw_snapshot is None or adjusted_snapshot is None:
                raise ValueError(f"missing raw lineage for symbol={symbol}, adjustment={adjustment}")
            raw = _normalize_source(raw_snapshot.frame, symbol, "raw")
            adjusted = _normalize_source(adjusted_snapshot.frame, symbol, "adj")
            adjusted = adjusted[["date", "symbol", "adj_open", "adj_high", "adj_low", "adj_close"]]
            merged = raw.merge(adjusted, on=["date", "symbol"], how="outer", indicator=True, validate="one_to_one")
            unmatched = merged[merged["_merge"] != "both"]
            if not unmatched.empty:
                examples = unmatched[["date", "symbol", "_merge"]].head(5).to_dict("records")
                raise ValueError(f"raw and adjusted date sets differ for symbol={symbol}, examples={examples}")
            merged = merged.drop(columns="_merge")
            lineage_id = sha256_bytes(
                canonical_json(
                    {
                        "symbol": symbol,
                        "raw_snapshot_id": raw_snapshot.snapshot_id,
                        "adjusted_snapshot_id": adjusted_snapshot.snapshot_id,
                        "adjustment": adjustment,
                    }
                )
            )[:16]
            merged["asset_type"] = "ETF"
            merged["market"] = "CN"
            merged["source"] = "AKShare"
            merged["adjust_type"] = adjustment
            merged["schema_version"] = schema_version
            merged["raw_snapshot_id"] = lineage_id
            panels.append(merged[PROCESSED_PRICE_COLUMNS])
            lineage_rows.append(
                {
                    "raw_snapshot_id": lineage_id,
                    "symbol": symbol,
                    "unadjusted_snapshot_id": raw_snapshot.snapshot_id,
                    "adjusted_snapshot_id": adjusted_snapshot.snapshot_id,
                    "adjust_type": adjustment,
                    "unadjusted_directory": str(raw_snapshot.directory),
                    "adjusted_directory": str(adjusted_snapshot.directory),
                }
            )
            if adjustment == "none":
                warnings.append("adjust_type=none: adjusted OHLC intentionally equals unadjusted OHLC")
        if not panels:
            raise ValueError("no raw snapshots were provided to the normalizer")
        panel = pd.concat(panels, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)
        return NormalizationResult(panel, lineage_rows, sorted(set(warnings)))


def _normalize_source(frame: pd.DataFrame, symbol: str, prefix: str) -> pd.DataFrame:
    missing = [column for column in AKSHARE_ETF_COLUMN_MAP if column not in frame.columns]
    if missing:
        raise MarketDataError(f"AKShare ETF response missing columns: {missing}")
    out = frame.rename(columns=AKSHARE_ETF_COLUMN_MAP).copy()
    selected = list(AKSHARE_ETF_COLUMN_MAP.values())
    out = out[selected]
    out["date"] = pd.to_datetime(out["date"], errors="raise").dt.normalize()
    out["symbol"] = str(symbol)
    for column in ["open", "high", "low", "close", "volume", "amount"]:
        out[column] = pd.to_numeric(out[column], errors="raise")
    rename = {column: f"{prefix}_{column}" for column in ["open", "high", "low", "close"]}
    out = out.rename(columns=rename)
    if prefix == "adj":
        return out[["date", "symbol", "adj_open", "adj_high", "adj_low", "adj_close", "volume", "amount"]]
    return out[["date", "symbol", "raw_open", "raw_high", "raw_low", "raw_close", "volume", "amount"]]
