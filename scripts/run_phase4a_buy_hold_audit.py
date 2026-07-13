from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from quant_lab.audit.buy_hold import adjusted_close_reinvestment_audit
from quant_lab.backtest.corporate_actions import load_event_book
from quant_lab.data.reliability import write_json
from quant_lab.research.experiment import DATASET


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "validation"])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "configs/research/etf_momentum_trend_v1.1-audited.json").read_text(encoding="utf-8"))
    start, end = config["splits"][args.split]
    panel = pd.read_csv(root / DATASET / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    panel = panel.loc[panel["date"].between(start, end)].copy()
    symbol = config["benchmarks"]["primary"]
    symbol_dates = sorted(panel.loc[panel.symbol == symbol, "date"].unique())
    audit_start = symbol_dates[config["account"]["liquidity_lookback"] + 1]
    events = load_event_book(root / config["corporate_action_event_book"])
    path, audit = adjusted_close_reinvestment_audit(panel, symbol, events, audit_start)
    output = root / "artifacts/audit/phase4a/buy_hold"
    output.mkdir(parents=True, exist_ok=True)
    path.to_csv(output / f"{args.split}_reinvestment_path.csv", index=False)
    write_json(output / f"{args.split}.json", audit)
    print(json.dumps(audit, ensure_ascii=False))
    if audit["status"] != "PASSED":
        raise RuntimeError("adjusted-close reinvestment audit failed")


if __name__ == "__main__":
    main()
