from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd
import tushare as ts

from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType


ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "data/research/etf_rotation_v1/processed/request=7389ca5cff9e5b64/dataset=38cc7be1392c33c1/price_panel.csv"
OUTPUT = ROOT / "artifacts/audit/phase4a/corporate_actions"
TUSHARE_DOC = "https://tushare.pro/document/2?doc_id=120"

NON_CASH_EVENTS = {
    ("510500", "2022-08-29"): {
        "event_id": "510500-20220826-SPLIT", "event_type": "SHARE_SPLIT",
        "effective_date": "2022-08-26", "share_ratio": 1.14539, "rounding_rule": "CEIL",
        "source": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-08-23/510500_20220823_1_aMMa3ZNB.pdf",
    },
    ("512100", "2022-09-05"): {
        "event_id": "512100-20220902-MERGE", "event_type": "SHARE_MERGE",
        "effective_date": "2022-09-02", "share_ratio": 0.36555, "rounding_rule": "CEIL",
        "source": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-09-05/512100_20220905_1_UJdHwEYe.pdf",
    },
    ("512480", "2021-03-29"): {
        "event_id": "512480-20210326-SPLIT", "event_type": "SHARE_SPLIT",
        "effective_date": "2021-03-26", "share_ratio": 2.0, "rounding_rule": "EXACT",
        "source": "https://www.sse.com.cn/disclosure/fund/announcement/c/2021-03-17/512480_20210317_1.pdf",
    },
    ("512480", "2026-07-03"): {
        "event_id": "512480-20260702-SPLIT", "event_type": "SHARE_SPLIT",
        "effective_date": "2026-07-02", "share_ratio": 2.0, "rounding_rule": "EXACT",
        "source": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-07-03/512480_20260703_WPHJ.pdf",
    },
    ("513100", "2022-01-14"): {
        "event_id": "513100-20220113-SPLIT", "event_type": "SHARE_SPLIT",
        "effective_date": "2022-01-13", "share_ratio": 5.0, "rounding_rule": "EXACT",
        "source": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-01-04/513100_20220104_1_0U96WMU8.pdf",
    },
}


def canonical_hash(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def factor_changes(panel: pd.DataFrame) -> pd.DataFrame:
    ordered = panel.sort_values(["symbol", "date"]).copy()
    ordered["previous_factor"] = ordered.groupby("symbol")["adj_factor"].shift(1)
    return ordered.loc[
        ordered["previous_factor"].notna()
        & ((ordered["adj_factor"] - ordered["previous_factor"]).abs() > 1e-12),
        ["date", "symbol", "previous_factor", "adj_factor"],
    ].copy()


def download_announcement(url: str, destination: Path) -> str:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 Phase4A-audit"})
    with urlopen(request, timeout=30) as response:
        content = response.read()
    if not content.startswith(b"%PDF"):
        raise RuntimeError(f"announcement is not a PDF: {url}")
    destination.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def as_iso(value) -> str | None:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return None
    text = str(value).strip()
    return pd.to_datetime(text, format="%Y%m%d").date().isoformat()


def main() -> None:
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        raise RuntimeError("TUSHARE_TOKEN is required")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    raw_dir = OUTPUT / "raw"
    announcement_dir = raw_dir / "announcements"
    announcement_dir.mkdir(parents=True, exist_ok=True)

    panel = pd.read_csv(PANEL, dtype={"symbol": str}, parse_dates=["date"])
    changes = factor_changes(panel)
    pro = ts.pro_api(token)
    raw_dividends: list[dict] = []
    for symbol in sorted(panel["symbol"].unique()):
        suffix = ".SZ" if symbol.startswith(("15", "16")) else ".SH"
        frame = pro.fund_div(ts_code=f"{symbol}{suffix}")
        if frame.empty:
            continue
        rows = json.loads(frame.where(pd.notna(frame), None).to_json(orient="records", force_ascii=False))
        raw_dividends.extend(rows)
    (raw_dir / "fund_div.json").write_text(
        json.dumps({"source": TUSHARE_DOC, "rows": raw_dividends}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    dividend_by_ex: dict[tuple[str, str], dict] = {}
    for row in raw_dividends:
        if row.get("div_proc") != "实施" or not row.get("ex_date"):
            continue
        dividend_by_ex[(str(row["ts_code"]).split(".")[0], as_iso(row["ex_date"]))] = row

    announcement_hashes: dict[str, str] = {}
    for spec in NON_CASH_EVENTS.values():
        url = spec["source"]
        filename = url.rsplit("/", 1)[-1]
        announcement_hashes[url] = download_announcement(url, announcement_dir / filename)

    events: list[CorporateActionEvent] = []
    inventory: list[dict] = []
    unresolved: list[dict] = []
    for row in changes.itertuples(index=False):
        symbol = str(row.symbol)
        observation = pd.Timestamp(row.date).date().isoformat()
        key = (symbol, observation)
        if key in NON_CASH_EVENTS:
            spec = NON_CASH_EVENTS[key]
            event = CorporateActionEvent.from_dict({
                **spec,
                "symbol": symbol,
                "record_date": None,
                "ex_date": None,
                "pay_date": None,
                "cash_per_share": None,
                "factor_observation_date": observation,
                "source_hash": announcement_hashes[spec["source"]],
                "verification_status": "VERIFIED",
            })
            classification = "VERIFIED_NON_CASH"
        else:
            div = dividend_by_ex.get(key)
            if div is None:
                unresolved.append({"symbol": symbol, "factor_observation_date": observation})
                continue
            normalized = {name: div.get(name) for name in sorted(div)}
            event = CorporateActionEvent(
                event_id=f"{symbol}-{observation.replace('-', '')}-CASH",
                symbol=symbol,
                event_type=CorporateActionType.CASH_DISTRIBUTION,
                record_date=pd.Timestamp(as_iso(div["record_date"])).date(),
                ex_date=pd.Timestamp(observation).date(),
                pay_date=pd.Timestamp(as_iso(div["pay_date"])).date(),
                cash_per_share=float(div["div_cash"]),
                source=TUSHARE_DOC,
                source_hash=canonical_hash(normalized),
                verification_status="VERIFIED",
                factor_observation_date=pd.Timestamp(observation).date(),
            )
            classification = "VERIFIED_CASH_DISTRIBUTION"
        events.append(event)
        inventory.append({
            "symbol": symbol,
            "factor_observation_date": observation,
            "previous_factor": float(row.previous_factor),
            "adj_factor": float(row.adj_factor),
            "classification": classification,
            "event_id": event.event_id,
            "event_type": event.event_type.value,
            "source": event.source,
            "source_hash": event.source_hash,
        })

    payload = {
        "schema_version": "phase4a-corporate-actions-v1",
        "dataset_id": "38cc7be1392c33c1",
        "events": [event.to_dict() for event in sorted(events, key=lambda item: item.event_id)],
    }
    (OUTPUT / "event_book.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    pd.DataFrame(inventory).sort_values(["factor_observation_date", "symbol"]).to_csv(
        OUTPUT / "event_inventory.csv", index=False
    )
    audit = {
        "status": "PASSED" if len(events) == len(changes) and not unresolved else "FAILED",
        "factor_changes": int(len(changes)),
        "classified_events": len(events),
        "cash_distributions": sum(event.event_type is CorporateActionType.CASH_DISTRIBUTION for event in events),
        "share_events": sum(event.event_type is not CorporateActionType.CASH_DISTRIBUTION for event in events),
        "unresolved": unresolved,
        "event_book_sha256": hashlib.sha256((OUTPUT / "event_book.json").read_bytes()).hexdigest(),
    }
    (OUTPUT / "corporate_action_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(audit, ensure_ascii=False))
    if audit["status"] != "PASSED":
        raise RuntimeError("corporate-action event classification is incomplete")


if __name__ == "__main__":
    main()
