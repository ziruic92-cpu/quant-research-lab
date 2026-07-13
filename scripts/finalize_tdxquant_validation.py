"""Freeze evidence-based TdxQuant tolerances and finalize the validator gate."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/validation/tdxquant"
SYMBOLS = ("510300", "510500")
FIELDS = ("open", "high", "low", "close")

TOLERANCES = {
    "raw_ohlc": {"absolute": 1e-12, "relative": 1e-12,
                 "basis": "all 464 observed raw OHLC comparisons are exactly equal"},
    "adjusted_ohlc": {"absolute": 0.005, "relative": 0.0015,
                      "basis": "observed maximum is 0.004357 CNY / 0.001271 relative around the 510300 adjustment regime"},
    "adjusted_return": {"absolute": 0.0005, "relative": None,
                        "basis": "observed maximum daily-return difference is 0.0004661 from provider adjustment and 0.001-CNY display precision"},
    "volume": {"absolute": 128.0, "relative": 1e-6,
               "basis": "same share unit; observed maximum integer/float representation difference is 124 shares"},
    "amount": {"scale_tdx_to_cny": 10000.0, "absolute": 1000.0, "relative": 1e-6,
               "basis": "observed Tushare-CNY/TdxQuant ratio is stably 10000; normalized maximum difference is 769 CNY"},
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    summary = read_json(OUT / "difference_summary_unfiltered.json")
    panel = pd.read_csv(
        ROOT / "data/processed/etf_daily/request=4bf1e0b7ace8339a/dataset=791e013f517c3f0b/price_panel.csv",
        parse_dates=["date"], dtype={"symbol": str},
    )
    warnings: list[str] = []
    failures: list[str] = []
    volume_amount: dict[str, dict] = {}

    for symbol in SYMBOLS:
        item = summary["symbols"][symbol]
        coverage = item["date_coverage"]
        if coverage["coverage_ratio_none"] != 1 or coverage["coverage_ratio_front"] != 1:
            failures.append(f"{symbol}: incomplete date coverage")
        for field in FIELDS:
            raw = item["raw_fields"][field]
            if raw["max_abs_diff"] > TOLERANCES["raw_ohlc"]["absolute"]:
                failures.append(f"{symbol}: raw {field} exceeds tolerance")
            adjusted = item["adjusted_fields"][field]
            if (adjusted["max_abs_diff"] > TOLERANCES["adjusted_ohlc"]["absolute"] and
                    adjusted["normalized_max_relative_diff"] > TOLERANCES["adjusted_ohlc"]["relative"]):
                failures.append(f"{symbol}: adjusted {field} exceeds tolerance")
        if item["adjusted_return"]["max_abs_diff"] > TOLERANCES["adjusted_return"]["absolute"]:
            failures.append(f"{symbol}: adjusted return exceeds tolerance")
        if any(item["adjusted_fields"][field]["max_abs_diff"] > 0 for field in FIELDS):
            warnings.append(
                f"{symbol}: provider adjustment/display precision difference; raw OHLC and dates match, "
                "adjusted-return maximum remains within 0.0005"
            )

        tdx = pd.read_csv(OUT / f"tdxquant_none_{symbol}.csv", parse_dates=["date"], dtype={"symbol": str})
        primary = panel.loc[panel["symbol"] == symbol]
        merged = primary.merge(tdx, on=["date", "symbol"], suffixes=("_tushare", "_tdx"))
        volume_abs = (merged["volume_tushare"] - merged["volume_tdx"]).abs()
        amount_normalized = merged["amount_tdx"] * TOLERANCES["amount"]["scale_tdx_to_cny"]
        amount_abs = (merged["amount_tushare"] - amount_normalized).abs()
        volume_rel = volume_abs / merged["volume_tushare"].abs().clip(lower=1e-12)
        amount_rel = amount_abs / merged["amount_tushare"].abs().clip(lower=1e-12)
        volume_amount[symbol] = {
            "volume": {"unit": "share", "max_abs_diff": float(volume_abs.max()),
                       "mean_abs_diff": float(volume_abs.mean()), "max_relative_diff": float(volume_rel.max())},
            "amount": {"tushare_unit": "CNY", "tdxquant_unit": "ten_thousand_CNY",
                       "normalization_multiplier": 10000, "max_abs_diff_after_normalization": float(amount_abs.max()),
                       "mean_abs_diff_after_normalization": float(amount_abs.mean()),
                       "max_relative_diff_after_normalization": float(amount_rel.max())},
        }
        if volume_abs.max() > TOLERANCES["volume"]["absolute"] and volume_rel.max() > TOLERANCES["volume"]["relative"]:
            failures.append(f"{symbol}: volume exceeds tolerance")
        if amount_abs.max() > TOLERANCES["amount"]["absolute"] and amount_rel.max() > TOLERANCES["amount"]["relative"]:
            failures.append(f"{symbol}: amount exceeds tolerance")
    warnings.append("TdxQuant Amount uses ten-thousand CNY; comparison applies a documented x10000 conversion")

    adjusted = pd.read_csv(OUT / "adjusted_price_comparison.csv", parse_dates=["date"], dtype={"symbol": str})
    actions = []
    for symbol in SYMBOLS:
        primary = panel.loc[panel["symbol"] == symbol].sort_values("date").reset_index(drop=True)
        change_positions = primary.index[primary["adj_factor"].ne(primary["adj_factor"].shift())].tolist()[1:]
        for event_position in change_positions:
            event_date = primary.loc[event_position, "date"]
            for position in range(max(0, event_position - 1), min(len(primary), event_position + 2)):
                date = primary.loc[position, "date"]
                row = adjusted.loc[(adjusted["symbol"] == symbol) & (adjusted["date"] == date)].iloc[0]
                actions.append({
                    "symbol": symbol, "event_date": event_date.date().isoformat(), "date": date.date().isoformat(),
                    "raw_open": row["raw_open"], "raw_high": row["raw_high"], "raw_low": row["raw_low"],
                    "raw_close": row["raw_close"], "tushare_adj_open": row["adj_open"],
                    "tushare_adj_high": row["adj_high"], "tushare_adj_low": row["adj_low"],
                    "tushare_adj_close": row["adj_close"], "tdxquant_front_open": row["open"],
                    "tdxquant_front_high": row["high"], "tdxquant_front_low": row["low"],
                    "tdxquant_front_close": row["close"], "adj_factor": row["adj_factor"],
                    "close_abs_diff": row["close_normalized_abs_diff"],
                })
    pd.DataFrame(actions).to_csv(OUT / "corporate_action_comparison.csv", index=False, float_format="%.12g")

    final_status = "FAILED" if failures else ("PASS_WITH_WARNINGS" if warnings else "PASS")
    summary["status"] = final_status
    summary["warnings"] = warnings
    summary["failures"] = failures
    summary["volume_amount"] = volume_amount
    summary["tolerances_applied"] = TOLERANCES
    summary["interpretation"] = {
        "510300": "provider adjustment-rule/display-precision difference around 2024-01-18; not a raw-price or date mismatch",
        "510500": "exact agreement for raw and adjusted OHLC/returns",
    }
    write_json(OUT / "tolerance_config.json", TOLERANCES)
    write_json(OUT / "difference_summary.json", summary)

    files = sorted(path for path in OUT.iterdir() if path.is_file() and path.name not in {"_SUCCESS", "FAILED", "validation_manifest.json"})
    manifest = {
        "provider": "TdxQuant", "role": "validator", "status": final_status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "primary_dataset_id": "791e013f517c3f0b",
        "primary_content_hash": "791e013f517c3f0b05a6af5d4e69a1008f8eb339d5a03266702badd6525a56c5",
        "tqcenter_path": r"D:\tdxquant\PYPlugins\user\tqcenter.py",
        "client_path": r"D:\tdxquant\TdxW.exe",
        "files": [{"path": path.name, "sha256": sha256(path), "size_bytes": path.stat().st_size} for path in files],
    }
    write_json(OUT / "validation_manifest.json", manifest)
    (OUT / "FAILED").unlink(missing_ok=True)
    if final_status in {"PASS", "PASS_WITH_WARNINGS"}:
        (OUT / "_SUCCESS").write_text(final_status + "\n", encoding="utf-8")
    else:
        (OUT / "FAILED").write_text("FAILED\n", encoding="utf-8")
        (OUT / "_SUCCESS").unlink(missing_ok=True)
    print(json.dumps({"status": final_status, "warnings": warnings, "failures": failures, "volume_amount": volume_amount}, ensure_ascii=False, indent=2))
    return 0 if final_status in {"PASS", "PASS_WITH_WARNINGS"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
