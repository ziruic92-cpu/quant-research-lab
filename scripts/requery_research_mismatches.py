"""Targeted online verification for every saved research date mismatch."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

from quant_lab.data.symbols import SymbolMapper


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/research/etf_rotation_v1/raw/tushare"
DIAG = ROOT / "artifacts/diagnostics/research_data_date_mismatch"
CONFIG = ROOT / "configs/research/etf_rotation_v1.json"


def records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", date_format="iso", force_ascii=False))


def frames_match(online: pd.DataFrame, saved: pd.DataFrame, columns: list[str]) -> bool:
    if not columns:
        return False
    left = online[columns].sort_values(columns).reset_index(drop=True)
    right = saved[columns].sort_values(columns).reset_index(drop=True)
    try:
        pd.testing.assert_frame_equal(
            left, right, check_dtype=False, check_exact=False, rtol=1e-10, atol=1e-12,
        )
    except AssertionError:
        return False
    return True


def main() -> int:
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        raise RuntimeError("TUSHARE_TOKEN is unavailable in this process")
    import tushare as ts

    pro = ts.pro_api(token)
    mismatches = pd.read_csv(DIAG / "mismatch_dates.csv", dtype={"date": str})
    verified, results = [], []
    for item in mismatches.itertuples(index=False):
        symbol, compact = item.ts_code, item.date.replace("-", "")
        target = pd.Timestamp(compact)
        start, end = target - pd.Timedelta(days=7), target + pd.Timedelta(days=7)
        kwargs = {"ts_code": symbol, "start_date": start.strftime("%Y%m%d"), "end_date": end.strftime("%Y%m%d")}
        daily = pro.fund_daily(**kwargs)
        adj = pro.fund_adj(**kwargs)
        basic = pro.fund_basic(ts_code=symbol, market="E")
        exchange = "SSE" if symbol.endswith(".SH") else "SZSE"
        calendar = pro.trade_cal(exchange=exchange, start_date=kwargs["start_date"], end_date=kwargs["end_date"])
        daily["trade_date"] = daily["trade_date"].astype(str)
        adj["trade_date"] = adj["trade_date"].astype(str)
        calendar["cal_date"] = calendar["cal_date"].astype(str)

        saved_daily_dir = sorted((RAW / "fund_daily" / f"symbol={symbol}").glob("snapshot=*"))[0]
        saved_adj_dir = sorted((RAW / "fund_adj" / f"symbol={symbol}").glob("snapshot=*"))[0]
        saved_daily = pd.read_csv(saved_daily_dir / "response.csv", dtype={"trade_date": str})
        saved_adj = pd.read_csv(saved_adj_dir / "response.csv", dtype={"trade_date": str})
        saved_daily = saved_daily[saved_daily["trade_date"].between(kwargs["start_date"], kwargs["end_date"])]
        saved_adj = saved_adj[saved_adj["trade_date"].between(kwargs["start_date"], kwargs["end_date"])]
        compare_daily_columns = sorted(set(daily.columns) & set(saved_daily.columns))
        compare_adj_columns = sorted(set(adj.columns) & set(saved_adj.columns))
        daily_match = frames_match(daily, saved_daily, compare_daily_columns)
        adj_match = frames_match(adj, saved_adj, compare_adj_columns)
        actual_dates = sorted(pd.to_datetime(daily["trade_date"], format="%Y%m%d"))
        previous_dates = [date for date in actual_dates if date < target]
        next_dates = [date for date in actual_dates if date > target]
        factor_map = adj.set_index("trade_date")["adj_factor"].astype(float).to_dict()
        previous_date = previous_dates[-1].strftime("%Y%m%d") if previous_dates else None
        next_date = next_dates[0].strftime("%Y%m%d") if next_dates else None
        previous_factor = factor_map.get(previous_date)
        orphan_factor = factor_map.get(compact)
        next_factor = factor_map.get(next_date)
        is_open_rows = calendar.loc[calendar["cal_date"] == compact, "is_open"]
        is_open = int(is_open_rows.iloc[0]) if len(is_open_rows) else None
        verified_orphan = bool(
            daily_match and adj_match and is_open == 1 and compact not in set(daily["trade_date"])
            and compact in set(adj["trade_date"]) and previous_factor is not None and next_factor is not None
            and orphan_factor in {previous_factor, next_factor}
        )
        result = {
            "symbol": symbol, "target_date": target.date().isoformat(), "query": kwargs,
            "trade_calendar_is_open": is_open,
            "fund_daily_target_exists": compact in set(daily["trade_date"]),
            "fund_adj_target_exists": compact in set(adj["trade_date"]),
            "previous_actual_price_date": previous_date, "next_actual_price_date": next_date,
            "previous_factor": previous_factor, "orphan_factor": orphan_factor, "next_factor": next_factor,
            "fund_daily_snapshot_match": daily_match, "fund_adj_snapshot_match": adj_match,
            "verified_orphan_adjustment": verified_orphan,
            "fund_basic": records(basic), "fund_daily": records(daily), "fund_adj": records(adj),
            "trade_calendar": records(calendar),
            "saved_daily_snapshot_path": str(saved_daily_dir), "saved_adj_snapshot_path": str(saved_adj_dir),
        }
        path = DIAG / f"{compact}_targeted_requery.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        results.append(result)
        if verified_orphan:
            verified.append(f"{symbol}:{target.date().isoformat()}")
    (DIAG / "targeted_requeries.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (DIAG / "verified_orphans.json").write_text(
        json.dumps({"verified_orphan_dates": verified}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    universe_metadata = []
    for member in config["universe"]["symbols"]:
        provider_symbol = SymbolMapper.to_tushare(member["symbol"])
        basic = pro.fund_basic(ts_code=provider_symbol, market="E")
        universe_metadata.append({
            "symbol": member["symbol"],
            "provider_symbol": provider_symbol,
            "rows": len(basic),
            "records": records(basic),
        })
    (DIAG / "universe_metadata.json").write_text(
        json.dumps(universe_metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"targeted_requeries={len(results)}")
    print(f"verified_orphans={len(verified)}")
    print(f"universe_metadata={len(universe_metadata)}")
    print(f"output={DIAG}")
    return 0 if len(verified) == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
