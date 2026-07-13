from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from quant_lab.audit.reference_ledger import reconcile_ledgers, replay_reference_ledger
from quant_lab.backtest.corporate_actions import load_event_book
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.data.reliability import write_json
from quant_lab.research.experiment import DATASET
from quant_lab.research.phase4a_experiment import stress_account_config


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "validation"])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "configs/research/etf_momentum_trend_v1.1-audited.json").read_text(encoding="utf-8"))
    split_start, split_end = config["splits"][args.split]
    experiments = [
        path for path in (root / "outputs/research/etf_momentum_trend_v1.1-audited").glob(f"{args.split}-*")
        if (path / "_SUCCESS").is_file()
    ]
    if len(experiments) != 1:
        raise RuntimeError(f"expected one successful audited experiment, found {len(experiments)}")
    experiment = experiments[0]
    signal_rows = pd.read_csv(experiment / "signals.csv", dtype={"symbol": str})
    signals = [
        Signal(pd.Timestamp(row.date).date(), str(row.symbol), float(row.target_weight), SignalAction(row.action))
        for row in signal_rows.itertuples(index=False)
    ]
    panel = pd.read_csv(root / DATASET / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    panel = panel.loc[panel["date"].between(split_start, split_end)].copy()
    events = load_event_book(root / config["corporate_action_event_book"])
    account_config = stress_account_config(config)
    result = AccountBacktestEngine(account_config).run(panel, signals, events)
    reference = replay_reference_ledger(account_config.initial_cash, result.trades, result.event_log, panel)
    reconciliation = reconcile_ledgers(result, reference)
    if reconciliation["status"] != "PASSED":
        raise RuntimeError("stress reference ledger reconciliation failed")
    baseline = json.loads((experiment / "performance.json").read_text(encoding="utf-8"))
    output = root / "artifacts/audit/phase4a/stress"
    output.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": "PASSED",
        "split": args.split,
        "profile": {
            "commission_rate": account_config.commission_rate,
            "minimum_commission_per_order": account_config.minimum_commission_per_order,
            "slippage_formula": "10 + 20 * sqrt(participation / 10%) bps",
        },
        "baseline_total_return": baseline["total_return"],
        "stress_total_return": result.metrics["total_return"],
        "stress_terminal_nav": float(result.portfolio_history.nav.iloc[-1]),
        "fill_count": int(len(result.trades)),
        "reference_ledger": reconciliation,
    }
    write_json(output / f"{args.split}.json", payload)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
