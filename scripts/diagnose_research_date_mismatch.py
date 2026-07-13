"""Persist complete daily/adjustment mismatch evidence from immutable raw snapshots."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/research/etf_rotation_v1/raw/tushare"
OUT = ROOT / "artifacts/diagnostics/research_data_date_mismatch"


def context(frame: pd.DataFrame, mismatch_dates: set[str], source: str) -> pd.DataFrame:
    frame = frame.sort_values("trade_date").reset_index(drop=True)
    indexes = frame.index[frame["trade_date"].isin(mismatch_dates)]
    selected = set()
    for index in indexes:
        selected.update(range(max(0, index - 5), min(len(frame), index + 6)))
    result = frame.loc[sorted(selected)].copy() if selected else frame.iloc[0:0].copy()
    result.insert(0, "source_interface", source)
    return result


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, mismatch_rows, daily_context, adj_context, requests = [], [], [], [], []
    for daily_dir in sorted((RAW / "fund_daily").glob("symbol=*/snapshot=*")):
        symbol = daily_dir.parent.name.split("=", 1)[1]
        adj_dirs = sorted((RAW / "fund_adj" / f"symbol={symbol}").glob("snapshot=*"))
        if not adj_dirs:
            raise FileNotFoundError(f"missing fund_adj snapshot for {symbol}")
        adj_dir = adj_dirs[-1]
        daily = pd.read_csv(daily_dir / "response.csv", dtype={"trade_date": str})
        adj = pd.read_csv(adj_dir / "response.csv", dtype={"trade_date": str})
        daily_dates, adj_dates = set(daily["trade_date"]), set(adj["trade_date"])
        left_only, right_only = sorted(daily_dates - adj_dates), sorted(adj_dates - daily_dates)
        all_mismatch = set(left_only + right_only)
        daily_meta = json.loads((daily_dir / "source_metadata.json").read_text(encoding="utf-8"))
        adj_meta = json.loads((adj_dir / "source_metadata.json").read_text(encoding="utf-8"))
        record = {
            "ts_code": symbol,
            "requested_start_date": daily_meta["start_date"],
            "requested_end_date": daily_meta["end_date"],
            "fund_daily_rows": len(daily), "fund_adj_rows": len(adj),
            "fund_daily_min_date": daily["trade_date"].min(), "fund_daily_max_date": daily["trade_date"].max(),
            "fund_adj_min_date": adj["trade_date"].min(), "fund_adj_max_date": adj["trade_date"].max(),
            "left_only_count": len(left_only), "right_only_count": len(right_only),
            "left_only_dates": left_only, "right_only_dates": right_only,
            "fund_daily_snapshot_path": str(daily_dir), "fund_adj_snapshot_path": str(adj_dir),
            "fund_daily_single_request": True, "fund_adj_single_request": True,
            "offset": None, "limit": None, "date_chunks": None,
            "provider_limit_checked": False,
        }
        summaries.append(record)
        for date in left_only:
            mismatch_rows.append({"ts_code": symbol, "date": date, "merge_status": "left_only"})
        for date in right_only:
            mismatch_rows.append({"ts_code": symbol, "date": date, "merge_status": "right_only"})
        if all_mismatch:
            dc = context(daily, all_mismatch, "fund_daily")
            ac = context(adj, all_mismatch, "fund_adj")
            dc.insert(1, "diagnostic_symbol", symbol)
            ac.insert(1, "diagnostic_symbol", symbol)
            daily_context.append(dc)
            adj_context.append(ac)
        requests.extend([
            {"interface": "fund_daily", "symbol": symbol, "snapshot_path": str(daily_dir), **daily_meta},
            {"interface": "fund_adj", "symbol": symbol, "snapshot_path": str(adj_dir), **adj_meta},
        ])

    mismatch_frame = pd.DataFrame(mismatch_rows, columns=["ts_code", "date", "merge_status"])
    mismatch_frame.to_csv(OUT / "mismatch_dates.csv", index=False)
    pd.concat(daily_context, ignore_index=True).to_csv(OUT / "fund_daily_context.csv", index=False)
    pd.concat(adj_context, ignore_index=True).to_csv(OUT / "fund_adj_context.csv", index=False)
    (OUT / "mismatch_summary.json").write_text(
        json.dumps({"status": "MISMATCH_FOUND", "symbols_checked": len(summaries),
                    "symbols_with_mismatch": sum(bool(item["left_only_count"] or item["right_only_count"]) for item in summaries),
                    "total_left_only": sum(item["left_only_count"] for item in summaries),
                    "total_right_only": sum(item["right_only_count"] for item in summaries),
                    "symbols": summaries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (OUT / "request_diagnostics.json").write_text(
        json.dumps({"current_provider_behavior": "one request per interface per symbol", "requests": requests},
                   ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    print(f"symbols_checked={len(summaries)}")
    print(f"mismatch_rows={len(mismatch_frame)}")
    print(f"output={OUT}")
    return 1 if len(mismatch_frame) else 0


if __name__ == "__main__":
    raise SystemExit(main())
