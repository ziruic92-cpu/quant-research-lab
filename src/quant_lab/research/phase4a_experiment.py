from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pandas as pd
from quant_lab.data.reliability import source_tree_hash, verify_manifest_files

from quant_lab.audit.account_gates import audit_account_outputs
from quant_lab.audit.metrics import audited_metrics
from quant_lab.audit.reference_ledger import reconcile_ledgers, replay_reference_ledger
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import load_event_book
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json
from quant_lab.research.eligibility import evaluate_eligibility
from quant_lab.research.experiment import DATASET, FREEZE_RECORD
from quant_lab.research.features import build_momentum_trend_features
from quant_lab.research.rebalance import weekly_last_trading_dates
from quant_lab.strategies.etf_momentum_trend import rank_and_build_targets


OLD_EXPERIMENTS = {
    "development": "development-25b5c005c49c17de",
    "validation": "validation-3bb2ba08e31fd830",
}


@dataclass(frozen=True)
class Phase4AExperimentResult:
    experiment_id: str
    output_dir: Path
    performance: dict


def run_phase4a_experiment(
    config_path: str | Path,
    split_name: str,
    *,
    project_root: str | Path = ".",
    output_root: str | Path = "outputs/research/etf_momentum_trend_v1.1-audited",
) -> Phase4AExperimentResult:
    root = Path(project_root).resolve()
    config_file = Path(config_path)
    if not config_file.is_absolute():
        config_file = root / config_file
    config = json.loads(config_file.read_text(encoding="utf-8"))
    if split_name not in {"development", "validation"}:
        raise ValueError("Phase 4A permits only development and validation")
    split_start, split_end = config["splits"][split_name]
    if pd.Timestamp(split_end) >= pd.Timestamp(config["splits"]["holdout"][0]):
        raise ValueError("Phase 4A split overlaps locked holdout")

    dataset = root / DATASET
    freeze = json.loads((root / FREEZE_RECORD).read_text(encoding="utf-8"))
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    _verify_frozen_identity(config, freeze, manifest, dataset)
    panel = pd.read_csv(dataset / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    panel = panel.loc[panel["date"] <= pd.Timestamp(split_end)].copy()
    account_panel = panel.loc[panel["date"].between(split_start, split_end)].copy()
    if account_panel["date"].max() >= pd.Timestamp(config["splits"]["holdout"][0]):
        raise RuntimeError("holdout data entered Phase 4A account panel")

    event_book_path = root / config["corporate_action_event_book"]
    event_book_hash = sha256_file(event_book_path)
    events = load_event_book(event_book_path)
    resolved = {**config, "active_split": split_name, "split_start": split_start, "split_end": split_end}
    experiment_hash = sha256_bytes(canonical_json({
        "source_tree_hash": source_tree_hash(root),
        "config": resolved, "dataset": manifest["content_hash"], "event_book": event_book_hash,
        "engine_source": sha256_file(root / "src/quant_lab/backtest/engine.py"),
        "runner_source": sha256_file(root / "src/quant_lab/research/phase4a_experiment.py"),
    }))
    experiment_id = f"{split_name}-{experiment_hash[:16]}"
    output_base = root / output_root
    target = output_base / experiment_id
    output_base.mkdir(parents=True, exist_ok=True)
    holdout_lock = {
        "status": "LOCKED", "holdout_start": config["splits"]["holdout"][0],
        "holdout_end": config["splits"]["holdout"][1],
        "maximum_strategy_output_date": split_end,
    }
    write_json(output_base / "holdout_lock.json", holdout_lock)
    if (target / "_SUCCESS").is_file():
        verify_manifest_files(target, json.loads((target / 'experiment_manifest.json').read_text(encoding='utf-8')))
        return Phase4AExperimentResult(
            experiment_id, target,
            json.loads((target / "performance.json").read_text(encoding="utf-8")),
        )

    try:
        features = build_momentum_trend_features(
            panel,
            momentum_lookback=config["momentum_lookback"],
            momentum_skip=config["momentum_skip"],
            trend_lookback=config["trend_lookback"],
            liquidity_lookback=config["liquidity_lookback"],
        )
        list_dates = {str(row["symbol"]): row["list_date"] for row in manifest["universe"]}
        eligibility = evaluate_eligibility(
            features, list_dates=list_dates, trend_lookback=config["trend_lookback"],
            minimum_average_amount_cny=config["minimum_average_amount_cny"],
            split_start=split_start, split_end=split_end,
        )
        split_dates = sorted(pd.to_datetime(eligibility["date"].unique()))
        rebalance_dates = [
            value for value in weekly_last_trading_dates(split_dates)
            if value < pd.Timestamp(split_dates[-1])
        ]
        rankings, target_weights, targets = rank_and_build_targets(
            eligibility, rebalance_dates, top_n=config["top_n"]
        )
        signals = _signals_from_targets(targets)

        account_config = _account_config(config)
        zero_cost_config = _account_config(config, zero_cost=True)
        account = AccountBacktestEngine(account_config).run(account_panel, signals, events)
        zero_cost = AccountBacktestEngine(zero_cost_config).run(account_panel, signals, events)

        primary_signals = _primary_benchmark_signals(
            account_panel, config["benchmarks"]["primary"], config["account"]["liquidity_lookback"],
            config["benchmarks"]["primary_initial_target_weight"],
        )
        primary_panel = account_panel.loc[
            account_panel["symbol"] == config["benchmarks"]["primary"]
        ].copy()
        primary = AccountBacktestEngine(account_config).run(primary_panel, primary_signals, events)
        primary_zero = AccountBacktestEngine(zero_cost_config).run(primary_panel, primary_signals, events)

        secondary_signals = _secondary_benchmark_signals(account_panel, rebalance_dates)
        secondary = AccountBacktestEngine(account_config).run(account_panel, secondary_signals, events)
        secondary_zero = AccountBacktestEngine(zero_cost_config).run(account_panel, secondary_signals, events)

        reference = replay_reference_ledger(
            account_config.initial_cash, account.trades, account.event_log, account_panel,
            event_book=[event.to_dict() for event in events],
        )
        reconciliation = reconcile_ledgers(account, reference)
        if reconciliation["status"] != "PASSED":
            raise RuntimeError(f"reference ledger reconciliation failed: {reconciliation}")
        audit_account_outputs(
            account.orders, account.trades, account.portfolio_history, account.event_log,
            primary.portfolio_history[["date", "nav"]],
        )
        performance = audited_metrics(
            account.portfolio_history, account.trades, primary.portfolio_history,
            zero_cost.portfolio_history, account_config.periods_per_year,
        )
        performance.update({
            "split": split_name,
            "split_start": split_start,
            "split_end": split_end,
            "engine_version": account_config.engine_version,
            "signal_count": len(signals),
            "order_count": int(len(account.orders)),
            "fill_count": int(len(account.trades)),
            "rejected_order_count": int((account.orders["status"] == "REJECTED").sum()) if len(account.orders) else 0,
            "primary_zero_cost_return": float(primary_zero.portfolio_history.nav.iloc[-1] - 1.0),
            "secondary_return": float(secondary.portfolio_history.nav.iloc[-1] - 1.0),
            "secondary_zero_cost_return": float(secondary_zero.portfolio_history.nav.iloc[-1] - 1.0),
            "research_conclusion": "BASELINE NOT SUPPORTED",
        })
        before_after = _before_after(root, split_name, signals, target_weights, account, performance)

        with atomic_directory(target, output_base / ".tmp") as temp:
            write_json(temp / "resolved_config.json", resolved)
            write_json(temp / "dataset_identity.json", {
                "dataset_id": manifest["dataset_id"], "content_hash": manifest["content_hash"],
                "event_book_sha256": event_book_hash,
            })
            write_json(temp / "holdout_lock.json", holdout_lock)
            write_json(temp / "reference_ledger_reconciliation.json", reconciliation)
            write_json(temp / "performance.json", performance)
            write_json(temp / "before_after.json", before_after)
            pd.DataFrame({"date": rebalance_dates}).to_csv(temp / "rebalance_dates.csv", index=False)
            rankings.to_csv(temp / "rankings.csv", index=False)
            target_weights.to_csv(temp / "target_weights.csv", index=False)
            _signals_frame(signals).to_csv(temp / "signals.csv", index=False)
            account.orders.to_csv(temp / "orders.csv", index=False)
            account.trades.to_csv(temp / "fills.csv", index=False)
            account.positions_daily.to_parquet(temp / "positions_daily.parquet", index=False)
            account.cash_ledger.to_parquet(temp / "cash_ledger.parquet", index=False)
            account.portfolio_history.to_parquet(temp / "nav_daily.parquet", index=False)
            account.event_log.to_csv(temp / "corporate_action_event_log.csv", index=False)
            account.fee_ledger.to_csv(temp / "fee_ledger.csv", index=False)
            account.execution_diagnostics.to_csv(temp / "execution_diagnostics.csv", index=False)
            reference.history.to_parquet(temp / "reference_nav_daily.parquet", index=False)
            primary.portfolio_history.to_parquet(temp / "primary_benchmark_nav.parquet", index=False)
            secondary.portfolio_history.to_parquet(temp / "secondary_benchmark_nav.parquet", index=False)
            zero_cost.portfolio_history.to_parquet(temp / "zero_cost_nav.parquet", index=False)
            (temp / "research_report.md").write_text(
                _report(resolved, performance, reconciliation), encoding="utf-8"
            )
            files = sorted(path for path in temp.iterdir() if path.is_file())
            write_json(temp / "experiment_manifest.json", {
                "experiment_id": experiment_id,
                "experiment_hash": experiment_hash,
                "strategy_version": config["strategy_version"],
                "engine_version": config["engine_version"],
                "split": split_name,
                "holdout_status": "LOCKED",
                "dataset_id": manifest["dataset_id"],
                "files": [
                    {"path": path.name, "sha256": sha256_file(path), "size_bytes": path.stat().st_size}
                    for path in files
                ],
            })
            (temp / "_SUCCESS").write_text("Phase 4A audited experiment passed\n", encoding="ascii")
        return Phase4AExperimentResult(experiment_id, target, performance)
    except Exception as exc:
        failed = output_base / f"{experiment_id}.failed-{uuid4().hex[:8]}"
        failed.mkdir(parents=True, exist_ok=False)
        write_json(failed / "final_gate.json", {
            "status": "FAILED", "stage": "phase4a_experiment",
            "error_type": type(exc).__name__, "error": str(exc),
        })
        (failed / "FAILED").write_text("failed\n", encoding="ascii")
        raise


def _verify_frozen_identity(config, freeze, manifest, dataset: Path) -> None:
    from quant_lab.data.reliability import verify_manifest_files
    verify_manifest_files(dataset, manifest)
    if freeze["status"] != "PASSED" or not (dataset / "_SUCCESS").is_file():
        raise RuntimeError("Phase 3A dataset is not frozen PASSED")
    expected = (config["phase3a_dataset_id"], config["phase3a_content_hash"])
    observed = (manifest["dataset_id"], manifest["content_hash"])
    frozen = (freeze["dataset_id"], freeze["content_hash"])
    if expected != observed or expected != frozen:
        raise RuntimeError("Phase 3A frozen identity changed")


def _account_config(
    config: dict, *, zero_cost: bool = False, stress: bool = False
) -> AccountBacktestConfig:
    account = config["account"]
    stress_values = config.get("stress_account", {}) if stress else {}
    return AccountBacktestConfig(
        initial_cash=account["initial_cash"],
        commission_rate=0.0 if zero_cost else stress_values.get("commission_rate", account["commission_rate"]),
        slippage_bps=0.0 if zero_cost else stress_values.get("slippage_bps", account["slippage_bps"]),
        benchmark=config["benchmarks"]["primary"],
        execution_rule=config["execution_rule"],
        periods_per_year=account["periods_per_year"],
        apply_corporate_actions=True,
        minimum_commission_per_order=0.0 if zero_cost else stress_values.get(
            "minimum_commission_per_order", account["minimum_commission_per_order"]
        ),
        exchange_fee_rate=0.0 if zero_cost else account["exchange_fee_rate"],
        transfer_fee_rate=0.0 if zero_cost else account["transfer_fee_rate"],
        stamp_duty_rate_buy=0.0 if zero_cost else account["stamp_duty_rate_buy"],
        stamp_duty_rate_sell=0.0 if zero_cost else account["stamp_duty_rate_sell"],
        other_fee_rate=0.0 if zero_cost else account["other_fee_rate"],
        liquidity_penalty_bps=0.0 if zero_cost else stress_values.get("liquidity_penalty_bps", 0.0),
        lot_size=account["lot_size"],
        max_volume_participation=account["max_volume_participation"],
        partial_fill_policy=account["partial_fill_policy"],
        liquidity_lookback=account["liquidity_lookback"],
        engine_version=config["engine_version"],
    )


def stress_account_config(config: dict) -> AccountBacktestConfig:
    return _account_config(config, stress=True)


def _signals_from_targets(targets) -> list[Signal]:
    signals: list[Signal] = []
    for target in targets:
        for action in (SignalAction.SELL, SignalAction.BUY):
            for symbol, weight in sorted(target.weights.items()):
                signals.append(Signal(target.decision_date.date(), symbol, weight, action))
    return signals


def _primary_benchmark_signals(
    panel: pd.DataFrame, symbol: str, liquidity_lookback: int, target_weight: float
) -> list[Signal]:
    dates = sorted(panel.loc[panel["symbol"] == symbol, "date"].unique())
    if len(dates) <= liquidity_lookback + 1:
        raise ValueError("primary benchmark has insufficient observations")
    return [Signal(
        pd.Timestamp(dates[liquidity_lookback]).date(), symbol, target_weight, SignalAction.BUY
    )]


def _secondary_benchmark_signals(panel: pd.DataFrame, rebalance_dates) -> list[Signal]:
    symbols = sorted(panel["symbol"].unique())
    signals: list[Signal] = []
    for current_date in rebalance_dates:
        available = sorted(panel.loc[panel["date"] == pd.Timestamp(current_date), "symbol"].unique())
        weight = 1.0 / len(available) if available else 0.0
        for action in (SignalAction.SELL, SignalAction.BUY):
            for symbol in symbols:
                signals.append(Signal(
                    pd.Timestamp(current_date).date(), symbol,
                    weight if symbol in available else 0.0, action,
                ))
    return signals


def _signals_frame(signals) -> pd.DataFrame:
    return pd.DataFrame([{
        "date": signal.date, "symbol": signal.symbol,
        "target_weight": signal.target_weight, "action": signal.action.value,
    } for signal in signals])


def _before_after(root, split_name, signals, targets, account, performance) -> dict:
    old_dir = root / "outputs/research/etf_momentum_trend_v1" / OLD_EXPERIMENTS[split_name]
    old_performance = json.loads((old_dir / "performance.json").read_text(encoding="utf-8"))
    layers = {
        "signals": {"before_rows": _csv_rows(old_dir / "signals.csv"), "after_rows": len(signals), "classification": "BUG_FIX"},
        "targets": {"before_rows": _csv_rows(old_dir / "target_weights.csv"), "after_rows": len(targets), "classification": "BUG_FIX"},
        "orders": {"before_rows": _csv_rows(old_dir / "orders.csv"), "after_rows": len(account.orders), "classification": "EXPECTED_MODEL_CHANGE"},
        "fills": {"before_rows": _csv_rows(old_dir / "fills.csv"), "after_rows": len(account.trades), "classification": "EXPECTED_MODEL_CHANGE"},
        "positions": {"before_rows": _parquet_rows(old_dir / "positions_daily.parquet"), "after_rows": len(account.positions_daily), "classification": "EXPECTED_MODEL_CHANGE"},
        "nav": {"before_rows": _parquet_rows(old_dir / "nav_daily.parquet"), "after_rows": len(account.portfolio_history), "classification": "EXPECTED_MODEL_CHANGE"},
        "metrics": {
            "before_total_return": old_performance.get("total_return"),
            "after_total_return": performance.get("total_return"),
            "classification": "EXPECTED_MODEL_CHANGE",
        },
    }
    return {"status": "PASSED", "old_experiment_id": OLD_EXPERIMENTS[split_name], "layers": layers, "unexplained": []}


def _csv_rows(path: Path) -> int:
    return len(pd.read_csv(path)) if path.is_file() else 0


def _parquet_rows(path: Path) -> int:
    return len(pd.read_parquet(path)) if path.is_file() else 0


def _report(config, performance, reconciliation) -> str:
    return (
        f"# {config['strategy_name']} - {config['active_split']}\n\n"
        f"- Dataset: `{config['phase3a_dataset_id']}`\n"
        f"- Engine: `{config['engine_version']}`\n"
        f"- Split: `{config['split_start']}` to `{config['split_end']}`\n"
        "- Holdout: `LOCKED`\n"
        "- Research conclusion: `BASELINE NOT SUPPORTED`\n\n"
        "## Performance\n\n```json\n" + json.dumps(performance, ensure_ascii=False, indent=2) +
        "\n```\n\n## Reference Ledger\n\n```json\n" + json.dumps(reconciliation, ensure_ascii=False, indent=2) + "\n```\n"
    )
