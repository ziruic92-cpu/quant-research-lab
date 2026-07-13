"""Fetch official TdxQuant ETF data and compare it with the frozen Tushare dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts" / "validation" / "tdxquant"
DATASET = (
    ROOT
    / "data/processed/etf_daily/request=4bf1e0b7ace8339a"
    / "dataset=791e013f517c3f0b"
)
EXPECTED_HASH = "791e013f517c3f0b05a6af5d4e69a1008f8eb339d5a03266702badd6525a56c5"
SYMBOLS = ("510300", "510500")
FIELDS = ("open", "high", "low", "close")


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_tushare() -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    if manifest["dataset_id"] != "791e013f517c3f0b" or manifest["content_hash"] != EXPECTED_HASH:
        raise RuntimeError("frozen Tushare dataset identity changed")
    panel = pd.read_csv(DATASET / "price_panel.csv", parse_dates=["date"])
    return panel, manifest


def import_tq():
    module_path = Path(os.getenv("TDXQUANT_PYTHON_PATH", r"D:\tdxquant\PYPlugins\user"))
    sys.path.insert(0, str(module_path))
    from tqcenter import tq
    import tqcenter

    tq.initialize(__file__)
    return tq, str(Path(tqcenter.__file__).resolve())


def response_to_frame(response: dict[str, Any], provider_symbol: str) -> pd.DataFrame:
    columns: dict[str, pd.Series] = {}
    for source_name, value in response.items():
        if not isinstance(value, pd.DataFrame) or value.empty:
            continue
        if provider_symbol in value.columns:
            series = value[provider_symbol]
        elif len(value.columns) == 1:
            series = value.iloc[:, 0]
        else:
            continue
        columns[source_name.lower()] = series
    frame = pd.DataFrame(columns)
    if frame.empty:
        raise RuntimeError(f"empty TdxQuant response for {provider_symbol}")
    frame.index = pd.to_datetime(frame.index)
    frame.index.name = "date"
    frame = frame.reset_index().sort_values("date").drop_duplicates("date", keep=False)
    required = set(FIELDS)
    if not required.issubset(frame.columns):
        raise RuntimeError(f"missing TdxQuant fields: {sorted(required.difference(frame.columns))}")
    return frame


def fetch_all() -> tuple[dict[tuple[str, str], pd.DataFrame], dict[str, Any]]:
    tq, module_file = import_tq()
    frames: dict[tuple[str, str], pd.DataFrame] = {}
    metadata: dict[str, Any] = {
        "provider": "TdxQuant",
        "role": "validator",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "tqcenter_path": module_file,
        "client_executable_path": r"D:\tdxquant\TdxW.exe",
        "start_date": "2024-01-01",
        "end_date": "2024-03-31",
        "requests": [],
    }
    try:
        for symbol in SYMBOLS:
            provider_symbol = f"{symbol}.SH"
            for adjustment in ("none", "front"):
                response = tq.get_market_data(
                    field_list=[],
                    stock_list=[provider_symbol],
                    start_time="20240101",
                    end_time="20240331",
                    count=-1,
                    dividend_type=adjustment,
                    period="1d",
                    fill_data=False,
                )
                frame = response_to_frame(response, provider_symbol)
                frame.insert(1, "symbol", symbol)
                path = OUTPUT / f"tdxquant_{adjustment}_{symbol}.csv"
                frame.to_csv(path, index=False, lineterminator="\n", float_format="%.12g")
                frames[(symbol, adjustment)] = frame
                metadata["requests"].append(
                    {
                        "symbol": symbol,
                        "provider_symbol": provider_symbol,
                        "dividend_type": adjustment,
                        "rows": len(frame),
                        "date_min": frame["date"].min().date().isoformat(),
                        "date_max": frame["date"].max().date().isoformat(),
                        "duplicate_dates": int(frame["date"].duplicated().sum()),
                        "null_cells": int(frame.isna().sum().sum()),
                        "fields": frame.columns.tolist(),
                        "file": path.name,
                        "sha256": file_sha256(path),
                    }
                )
    finally:
        tq.close()
    return frames, metadata


def stats(values: pd.Series) -> dict[str, Any]:
    clean = pd.to_numeric(values, errors="coerce").dropna().abs()
    return {
        "matched_rows": int(len(clean)),
        "max_abs_diff": float(clean.max()) if len(clean) else None,
        "mean_abs_diff": float(clean.mean()) if len(clean) else None,
        "median_abs_diff": float(clean.median()) if len(clean) else None,
        "p95_abs_diff": float(clean.quantile(0.95)) if len(clean) else None,
        "p99_abs_diff": float(clean.quantile(0.99)) if len(clean) else None,
    }


def compare(panel: pd.DataFrame, frames: dict[tuple[str, str], pd.DataFrame]) -> dict[str, Any]:
    raw_rows, adjusted_rows, return_rows, action_rows = [], [], [], []
    summary: dict[str, Any] = {"status": "COLLECTED_WITHOUT_TOLERANCE", "symbols": {}}
    for symbol in SYMBOLS:
        primary = panel.loc[panel["symbol"].astype(str) == symbol].copy().sort_values("date")
        primary["symbol"] = primary["symbol"].astype(str)
        raw = frames[(symbol, "none")].copy()
        front = frames[(symbol, "front")].copy()
        primary_dates, raw_dates, front_dates = map(set, (primary["date"], raw["date"], front["date"]))
        common_raw = sorted(primary_dates & raw_dates)
        common_front = sorted(primary_dates & front_dates)
        symbol_summary: dict[str, Any] = {
            "date_coverage": {
                "tushare_count": len(primary_dates),
                "tdxquant_none_count": len(raw_dates),
                "tdxquant_front_count": len(front_dates),
                "common_none_count": len(common_raw),
                "common_front_count": len(common_front),
                "missing_in_tushare_none": sorted(d.date().isoformat() for d in raw_dates - primary_dates),
                "missing_in_tdxquant_none": sorted(d.date().isoformat() for d in primary_dates - raw_dates),
                "missing_in_tushare_front": sorted(d.date().isoformat() for d in front_dates - primary_dates),
                "missing_in_tdxquant_front": sorted(d.date().isoformat() for d in primary_dates - front_dates),
                "coverage_ratio_none": len(common_raw) / max(len(primary_dates | raw_dates), 1),
                "coverage_ratio_front": len(common_front) / max(len(primary_dates | front_dates), 1),
            },
            "raw_fields": {},
            "adjusted_fields": {},
        }
        raw_merge = primary.merge(raw, on=["date", "symbol"], suffixes=("_tushare", "_tdx"))
        front_merge = primary.merge(front, on=["date", "symbol"], suffixes=("_tushare", "_tdx"))
        anchor_date = pd.Timestamp(primary["adjustment_anchor_date"].iloc[0])
        anchor = front_merge.loc[front_merge["date"] == anchor_date]
        scale = float(anchor["adj_close"].iloc[0] / anchor["close"].iloc[0]) if len(anchor) else np.nan
        symbol_summary["front_anchor"] = {
            "date": anchor_date.date().isoformat(),
            "tdx_to_tushare_scale": scale,
        }
        for field in FIELDS:
            raw_merge[f"{field}_abs_diff"] = (raw_merge[f"raw_{field}"] - raw_merge[field]).abs()
            raw_merge[f"{field}_relative_diff"] = raw_merge[f"{field}_abs_diff"] / raw_merge[f"raw_{field}"].abs().clip(lower=1e-12)
            raw_stat = stats(raw_merge[f"{field}_abs_diff"])
            raw_stat["max_relative_diff"] = float(raw_merge[f"{field}_relative_diff"].max())
            raw_stat["mean_relative_diff"] = float(raw_merge[f"{field}_relative_diff"].mean())
            raw_stat["difference_dates"] = raw_merge.loc[raw_merge[f"{field}_abs_diff"] > 0, "date"].dt.date.astype(str).tolist()
            symbol_summary["raw_fields"][field] = raw_stat

            front_merge[f"{field}_original_abs_diff"] = (front_merge[f"adj_{field}"] - front_merge[field]).abs()
            front_merge[f"{field}_normalized_tdx"] = front_merge[field] * scale
            front_merge[f"{field}_normalized_abs_diff"] = (
                front_merge[f"adj_{field}"] - front_merge[f"{field}_normalized_tdx"]
            ).abs()
            adjusted_stat = stats(front_merge[f"{field}_normalized_abs_diff"])
            adjusted_stat["original_max_abs_diff"] = float(front_merge[f"{field}_original_abs_diff"].max())
            adjusted_stat["normalized_max_relative_diff"] = float(
                (front_merge[f"{field}_normalized_abs_diff"] / front_merge[f"adj_{field}"].abs().clip(lower=1e-12)).max()
            )
            symbol_summary["adjusted_fields"][field] = adjusted_stat

        raw_rows.append(raw_merge)
        adjusted_rows.append(front_merge)
        ret = front_merge[["date", "symbol", "adj_close", "close"]].copy()
        ret["tushare_adjusted_return"] = ret["adj_close"].pct_change()
        ret["tdxquant_front_return"] = ret["close"].pct_change()
        ret["return_diff"] = ret["tushare_adjusted_return"] - ret["tdxquant_front_return"]
        return_rows.append(ret)
        ret_clean = ret["return_diff"].dropna()
        symbol_summary["adjusted_return"] = {
            **stats(ret_clean),
            "max_signed_diff": float(ret_clean.abs().max()) if len(ret_clean) else None,
            "difference_dates": ret.loc[ret["return_diff"].abs() > 0, "date"].dt.date.astype(str).tolist(),
        }
        changes = primary.loc[primary["adj_factor"].ne(primary["adj_factor"].shift())].iloc[1:]
        symbol_summary["factor_change_status"] = "NO_FACTOR_CHANGE_IN_SAMPLE" if changes.empty else "FACTOR_CHANGES_FOUND"
        for index in changes.index:
            positions = primary.index.get_loc(index)
            for offset in (-1, 0, 1):
                pos = positions + offset
                if 0 <= pos < len(primary):
                    row = primary.iloc[pos].to_dict()
                    row["event_date"] = primary.loc[index, "date"]
                    action_rows.append(row)
        summary["symbols"][symbol] = symbol_summary

    pd.concat(raw_rows, ignore_index=True).to_csv(OUTPUT / "raw_price_comparison.csv", index=False, float_format="%.12g")
    pd.concat(adjusted_rows, ignore_index=True).to_csv(OUTPUT / "adjusted_price_comparison.csv", index=False, float_format="%.12g")
    pd.concat(return_rows, ignore_index=True).to_csv(OUTPUT / "adjusted_return_comparison.csv", index=False, float_format="%.12g")
    pd.DataFrame(action_rows).to_csv(OUTPUT / "corporate_action_comparison.csv", index=False, float_format="%.12g")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    if not args.collect:
        parser.error("--collect is required for the no-tolerance first pass")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    panel, manifest = load_tushare()
    frames, metadata = fetch_all()
    summary = compare(panel, frames)
    metadata["primary_dataset"] = {
        "dataset_id": manifest["dataset_id"],
        "content_hash": manifest["content_hash"],
        "processed_file": str(DATASET / "price_panel.csv"),
        "manifest": str(DATASET / "manifest.json"),
        "lineage": str(DATASET / "lineage.json"),
        "anchors": manifest["anchors"],
    }
    write_json(OUTPUT / "metadata.json", metadata)
    write_json(OUTPUT / "request.json", {"symbols": SYMBOLS, "start": "20240101", "end": "20240331", "period": "1d", "dividend_types": ["none", "front"]})
    checksums = {
        path.name: file_sha256(path)
        for path in OUTPUT.glob("*.csv")
        if path.is_file()
    }
    write_json(OUTPUT / "checksum.json", checksums)
    write_json(OUTPUT / "difference_summary_unfiltered.json", summary)
    print(json.dumps({"status": summary["status"], "requests": metadata["requests"], "summary_path": str(OUTPUT / "difference_summary_unfiltered.json")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
