from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from quant_lab.data.reliability import source_tree_hash, verify_manifest_files

from quant_lab.audit.account_gates import audit_account_outputs
from quant_lab.audit.metrics import audited_metrics
from quant_lab.audit.reference_ledger import reconcile_ledgers, replay_reference_ledger
from quant_lab.backtest.corporate_actions import load_event_book
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.data.reliability import (
    atomic_directory,
    canonical_json,
    sha256_bytes,
    sha256_file,
    write_json,
)
from quant_lab.research.experiment import DATASET, FREEZE_RECORD
from quant_lab.research.phase4a_experiment import (
    _account_config,
    _primary_benchmark_signals,
    _secondary_benchmark_signals,
    _signals_from_targets,
    stress_account_config,
)
from quant_lab.research.rebalance import weekly_last_trading_dates
from quant_lab.research.simple_strategies import (
    build_simple_strategy_features,
    build_simple_strategy_targets,
)
from quant_lab.research.strategy_diagnostics import (
    annual_path_metrics,
    point_in_time_regime_metrics,
    rolling_path_metrics,
    shift_rebalance_dates,
)


@dataclass(frozen=True)
class SimpleStrategyBenchmarkResult:
    benchmark_id: str
    output_dir: Path
    summary: pd.DataFrame


def run_simple_strategy_benchmark(
    config_path: str | Path = "configs/research/simple_strategy_benchmark_v1.json",
    *,
    project_root: str | Path = ".",
    output_root: str | Path = "outputs/research/simple_strategy_benchmark_v1",
) -> SimpleStrategyBenchmarkResult:
    root = Path(project_root).resolve()
    config_file = Path(config_path)
    if not config_file.is_absolute():
        config_file = root / config_file
    config = json.loads(config_file.read_text(encoding="utf-8"))
    _validate_config(config)

    dataset = root / DATASET
    freeze = json.loads((root / FREEZE_RECORD).read_text(encoding="utf-8"))
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    _verify_frozen_identity(config, freeze, manifest, dataset)
    panel = pd.read_csv(dataset / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    holdout_start = pd.Timestamp(config["splits"]["holdout"][0])
    maximum_end = max(pd.Timestamp(config["splits"][name][1]) for name in ("development", "validation"))
    panel = panel.loc[panel["date"] <= maximum_end].copy()
    if panel["date"].max() >= holdout_start:
        raise RuntimeError("locked holdout entered simple-strategy benchmark")

    source_files = [
        root / "src/quant_lab/research/simple_strategies.py",
        root / "src/quant_lab/research/strategy_diagnostics.py",
        root / "src/quant_lab/research/simple_strategy_benchmark.py",
        root / "src/quant_lab/backtest/engine.py",
    ]
    event_book_path = root / config["corporate_action_event_book"]
    benchmark_hash = sha256_bytes(canonical_json({
        "source_tree_hash": source_tree_hash(root),
        "config": config,
        "dataset": manifest["content_hash"],
        "event_book": sha256_file(event_book_path),
        "sources": {path.name: sha256_file(path) for path in source_files},
    }))
    benchmark_id = f"benchmark-{benchmark_hash[:16]}"
    output_base = root / output_root
    target = output_base / benchmark_id
    if (target / "_SUCCESS").is_file():
        verify_manifest_files(target, json.loads((target / 'benchmark_manifest.json').read_text(encoding='utf-8')))
        return SimpleStrategyBenchmarkResult(
            benchmark_id, target, pd.read_csv(target / "summary.csv")
        )

    features = build_simple_strategy_features(panel, **config["feature_parameters"])
    list_dates = {str(row["symbol"]): row["list_date"] for row in manifest["universe"]}
    events = load_event_book(event_book_path)
    summary_rows: list[dict] = []
    annual_frames: list[pd.DataFrame] = []
    rolling_frames: list[pd.DataFrame] = []
    regime_frames: list[pd.DataFrame] = []
    schedule_frames: list[pd.DataFrame] = []
    parameter_frames: list[pd.DataFrame] = []
    outputs: dict[tuple[str, str], dict] = {}
    feature_cache: dict[str, pd.DataFrame] = {"{}": features}

    for split_name in ("development", "validation"):
        split_start, split_end = config["splits"][split_name]
        account_panel = panel.loc[panel["date"].between(split_start, split_end)].copy()
        trading_dates = [pd.Timestamp(value) for value in sorted(account_panel["date"].unique())]
        base_rebalances = [
            value for value in weekly_last_trading_dates(trading_dates)
            if value < trading_dates[-1]
        ]
        account_config = _account_config(config)
        zero_cost_config = _account_config(config, zero_cost=True)
        stress_config = stress_account_config(config)

        primary_symbol = config["benchmarks"]["primary"]
        primary_panel = account_panel.loc[account_panel["symbol"] == primary_symbol].copy()
        primary_signals = _primary_benchmark_signals(
            account_panel,
            primary_symbol,
            config["account"]["liquidity_lookback"],
            config["benchmarks"]["primary_initial_target_weight"],
        )
        primary = AccountBacktestEngine(account_config).run(primary_panel, primary_signals, events)
        secondary_signals = _secondary_benchmark_signals(account_panel, base_rebalances)
        secondary = AccountBacktestEngine(account_config).run(account_panel, secondary_signals, events)
        benchmark_prices = panel.loc[
            (panel["symbol"] == config["regime_definition"]["benchmark"])
            & (panel["date"] <= pd.Timestamp(split_end)),
            ["date", "adj_close"],
        ]

        for strategy in config["strategies"]:
            strategy_name = strategy["name"]
            rankings, target_weights, targets = build_simple_strategy_targets(
                features,
                base_rebalances,
                strategy=strategy,
                list_dates=list_dates,
                minimum_average_amount_cny=config["minimum_average_amount_cny"],
                split_start=split_start,
                split_end=split_end,
            )
            signals = _signals_from_targets(targets)
            account = AccountBacktestEngine(account_config).run(account_panel, signals, events)
            zero_cost = AccountBacktestEngine(zero_cost_config).run(account_panel, signals, events)
            stress = AccountBacktestEngine(stress_config).run(account_panel, signals, events)

            reference = replay_reference_ledger(
                account_config.initial_cash, account.trades, account.event_log, account_panel,
                event_book=[event.to_dict() for event in events],
            )
            reconciliation = reconcile_ledgers(account, reference)
            if reconciliation["status"] != "PASSED":
                raise RuntimeError(
                    f"reference ledger failed for {split_name}/{strategy_name}: {reconciliation}"
                )
            audit_account_outputs(
                account.orders,
                account.trades,
                account.portfolio_history,
                account.event_log,
                primary.portfolio_history[["date", "nav"]],
            )
            metrics = audited_metrics(
                account.portfolio_history,
                account.trades,
                primary.portfolio_history,
                zero_cost.portfolio_history,
                account_config.periods_per_year,
            )
            metrics.update({
                "split": split_name,
                "strategy": strategy_name,
                "secondary_benchmark_return": float(secondary.portfolio_history["nav"].iloc[-1] - 1.0),
                "excess_vs_primary": float(metrics["total_return"] - metrics["benchmark_return"]),
                "excess_vs_secondary": float(
                    metrics["total_return"] - (secondary.portfolio_history["nav"].iloc[-1] - 1.0)
                ),
                "stress_total_return": float(stress.portfolio_history["nav"].iloc[-1] - 1.0),
                "stress_return_degradation": float(
                    metrics["total_return"] - (stress.portfolio_history["nav"].iloc[-1] - 1.0)
                ),
                "signal_count": len(signals),
                "fill_count": int(len(account.trades)),
                "reference_ledger_status": reconciliation["status"],
            })
            summary_rows.append(metrics)

            annual = annual_path_metrics(account.portfolio_history).assign(
                split=split_name, strategy=strategy_name
            )
            rolling = rolling_path_metrics(
                account.portfolio_history, config["rolling_windows"]
            ).assign(split=split_name, strategy=strategy_name)
            classified, regime = point_in_time_regime_metrics(
                account.portfolio_history,
                benchmark_prices,
                lookback=config["regime_definition"]["lookback"],
                bull_threshold=config["regime_definition"]["bull_threshold"],
                bear_threshold=config["regime_definition"]["bear_threshold"],
            )
            regime = regime.assign(split=split_name, strategy=strategy_name)
            annual_frames.append(annual)
            rolling_frames.append(rolling)
            regime_frames.append(regime)

            schedule_rows = []
            for offset in config["schedule_sensitivity_offsets"]:
                if int(offset) == 0:
                    sensitivity = account
                else:
                    shifted_dates = shift_rebalance_dates(base_rebalances, trading_dates, int(offset))
                    _, _, shifted_targets = build_simple_strategy_targets(
                        features,
                        shifted_dates,
                        strategy=strategy,
                        list_dates=list_dates,
                        minimum_average_amount_cny=config["minimum_average_amount_cny"],
                        split_start=split_start,
                        split_end=split_end,
                    )
                    sensitivity = AccountBacktestEngine(account_config).run(
                        account_panel, _signals_from_targets(shifted_targets), events
                    )
                schedule_rows.append({
                    "split": split_name,
                    "strategy": strategy_name,
                    "offset_sessions": int(offset),
                    "total_return": float(sensitivity.metrics["total_return"]),
                    "annual_return": float(sensitivity.metrics["annual_return"]),
                    "sharpe_ratio": float(sensitivity.metrics["sharpe_ratio"]),
                    "maximum_drawdown": float(sensitivity.metrics["max_drawdown"]),
                    "turnover": float(sensitivity.metrics["turnover"]),
                })
            schedule = pd.DataFrame(schedule_rows)
            schedule_frames.append(schedule)

            parameter_rows = []
            for variant in config["parameter_sensitivity"][strategy_name]:
                label = str(variant["label"])
                overrides = {key: value for key, value in variant.items() if key != "label"}
                if not overrides:
                    sensitivity = account
                else:
                    cache_key = canonical_json(overrides).decode("utf-8")
                    if cache_key not in feature_cache:
                        feature_cache[cache_key] = build_simple_strategy_features(
                            panel, **{**config["feature_parameters"], **overrides}
                        )
                    _, _, variant_targets = build_simple_strategy_targets(
                        feature_cache[cache_key],
                        base_rebalances,
                        strategy=strategy,
                        list_dates=list_dates,
                        minimum_average_amount_cny=config["minimum_average_amount_cny"],
                        split_start=split_start,
                        split_end=split_end,
                    )
                    sensitivity = AccountBacktestEngine(account_config).run(
                        account_panel, _signals_from_targets(variant_targets), events
                    )
                parameter_rows.append({
                    "split": split_name,
                    "strategy": strategy_name,
                    "parameter_label": label,
                    "feature_overrides": json.dumps(overrides, sort_keys=True),
                    "total_return": float(sensitivity.metrics["total_return"]),
                    "annual_return": float(sensitivity.metrics["annual_return"]),
                    "sharpe_ratio": float(sensitivity.metrics["sharpe_ratio"]),
                    "maximum_drawdown": float(sensitivity.metrics["max_drawdown"]),
                    "turnover": float(sensitivity.metrics["turnover"]),
                })
            parameter_frames.append(pd.DataFrame(parameter_rows))
            outputs[(split_name, strategy_name)] = {
                "rankings": rankings,
                "target_weights": target_weights,
                "signals": _signals_frame(signals),
                "account": account,
                "zero_cost": zero_cost,
                "stress": stress,
                "classified_regime": classified,
                "reconciliation": reconciliation,
                "metrics": metrics,
            }

    summary = pd.DataFrame(summary_rows)
    annual_all = pd.concat(annual_frames, ignore_index=True)
    rolling_all = pd.concat(rolling_frames, ignore_index=True)
    regime_all = pd.concat(regime_frames, ignore_index=True)
    schedule_all = pd.concat(schedule_frames, ignore_index=True)
    parameter_all = pd.concat(parameter_frames, ignore_index=True)
    report = _build_report(
        config, manifest, summary, rolling_all, regime_all, schedule_all, parameter_all
    )

    output_base.mkdir(parents=True, exist_ok=True)
    with atomic_directory(target, output_base / ".tmp") as temp:
        write_json(temp / "resolved_config.json", config)
        write_json(temp / "dataset_identity.json", {
            "dataset_id": manifest["dataset_id"],
            "content_hash": manifest["content_hash"],
            "event_book_sha256": sha256_file(event_book_path),
            "maximum_strategy_output_date": str(panel["date"].max().date()),
            "holdout_status": "LOCKED",
        })
        summary.to_csv(temp / "summary.csv", index=False, float_format="%.12g")
        annual_all.to_csv(temp / "annual_metrics.csv", index=False, float_format="%.12g")
        rolling_all.to_csv(temp / "rolling_metrics.csv", index=False, float_format="%.12g")
        regime_all.to_csv(temp / "regime_metrics.csv", index=False, float_format="%.12g")
        schedule_all.to_csv(temp / "schedule_sensitivity.csv", index=False, float_format="%.12g")
        parameter_all.to_csv(temp / "parameter_sensitivity.csv", index=False, float_format="%.12g")
        (temp / "research_report.md").write_text(report, encoding="utf-8")
        for (split_name, strategy_name), payload in outputs.items():
            strategy_dir = temp / "strategies" / split_name / strategy_name
            strategy_dir.mkdir(parents=True, exist_ok=True)
            write_json(strategy_dir / "metrics.json", payload["metrics"])
            write_json(strategy_dir / "reference_ledger_reconciliation.json", payload["reconciliation"])
            payload["rankings"].to_csv(strategy_dir / "rankings.csv", index=False)
            payload["target_weights"].to_csv(strategy_dir / "target_weights.csv", index=False)
            payload["signals"].to_csv(strategy_dir / "signals.csv", index=False)
            payload["account"].portfolio_history.to_parquet(strategy_dir / "nav_daily.parquet", index=False)
            payload["account"].trades.to_csv(strategy_dir / "fills.csv", index=False)
            payload["account"].orders.to_csv(strategy_dir / "orders.csv", index=False)
            payload["zero_cost"].portfolio_history.to_parquet(
                strategy_dir / "zero_cost_nav.parquet", index=False
            )
            payload["stress"].portfolio_history.to_parquet(
                strategy_dir / "stress_nav.parquet", index=False
            )
            payload["classified_regime"].to_csv(
                strategy_dir / "regime_daily.csv", index=False
            )
        write_json(temp / "benchmark_manifest.json", {
            "benchmark_id": benchmark_id,
            "benchmark_hash": benchmark_hash,
            "dataset_id": manifest["dataset_id"],
            "strategy_count": len(config["strategies"]),
            "splits": ["development", "validation"],
            "holdout_status": "LOCKED",
            "maximum_strategy_output_date": str(panel["date"].max().date()),
        })
    return SimpleStrategyBenchmarkResult(benchmark_id, target, summary)


def _validate_config(config: dict) -> None:
    if config["execution_rule"] != "t_plus_1_raw_open":
        raise ValueError("simple-strategy benchmark requires t_plus_1_raw_open")
    if config["mark_to_market"] != "raw_close":
        raise ValueError("simple-strategy benchmark requires raw_close valuation")
    if not config.get("strategies"):
        raise ValueError("at least one strategy must be pre-registered")
    names = [strategy["name"] for strategy in config["strategies"]]
    if len(names) != len(set(names)):
        raise ValueError("strategy names must be unique")
    sensitivity = config.get("parameter_sensitivity", {})
    if set(sensitivity) != set(names):
        raise ValueError("parameter sensitivity must be declared for every strategy")
    for name in names:
        variants = sensitivity[name]
        if not variants or not any(len(variant) == 1 and "label" in variant for variant in variants):
            raise ValueError(f"parameter sensitivity lacks baseline variant: {name}")
    holdout_start = pd.Timestamp(config["splits"]["holdout"][0])
    for split_name in ("development", "validation"):
        if pd.Timestamp(config["splits"][split_name][1]) >= holdout_start:
            raise ValueError(f"{split_name} overlaps locked holdout")


def _verify_frozen_identity(config, freeze, manifest, dataset: Path) -> None:
    from quant_lab.data.reliability import verify_manifest_files
    verify_manifest_files(dataset, manifest)
    expected = (config["phase3a_dataset_id"], config["phase3a_content_hash"])
    observed = (manifest["dataset_id"], manifest["content_hash"])
    frozen = (freeze["dataset_id"], freeze["content_hash"])
    if freeze["status"] != "PASSED" or expected != observed or expected != frozen:
        raise RuntimeError("Phase 3A frozen identity changed")
    if not (dataset / "_SUCCESS").is_file() or (dataset / "FAILED").exists():
        raise RuntimeError("Phase 3A publication marker is invalid")


def _signals_frame(signals) -> pd.DataFrame:
    return pd.DataFrame([{
        "date": signal.date,
        "symbol": signal.symbol,
        "target_weight": signal.target_weight,
        "action": signal.action.value,
    } for signal in signals])


def _build_report(config, manifest, summary, rolling, regime, schedule, parameter) -> str:
    columns = [
        "split", "strategy", "total_return", "cagr", "sharpe_ratio",
        "maximum_drawdown", "turnover", "cost_drag", "excess_vs_primary",
        "excess_vs_secondary", "stress_total_return",
    ]
    table = summary[columns].copy()
    for column in columns[2:]:
        table[column] = table[column].map(lambda value: f"{float(value):.4f}")
    validation = summary.loc[summary["split"] == "validation"].copy()
    supported = validation.loc[
        (validation["excess_vs_primary"] > 0)
        & (validation["excess_vs_secondary"] > 0)
        & (validation["sharpe_ratio"] > 0)
    ]
    rolling_summary = rolling.groupby(["split", "strategy", "window"])["total_return"].agg(
        minimum="min", median="median", maximum="max", positive_rate=lambda values: (values > 0).mean()
    ).reset_index()
    schedule_summary = schedule.groupby(["split", "strategy"])["total_return"].agg(
        minimum="min", median="median", maximum="max"
    ).reset_index()
    parameter_summary = parameter.groupby(["split", "strategy"])["total_return"].agg(
        minimum="min", median="median", maximum="max"
    ).reset_index()
    return (
        "# 简单 ETF 策略统一回测报告\n\n"
        f"- Dataset: `{manifest['dataset_id']}`\n"
        f"- Engine: `{config['engine_version']}`\n"
        "- Signal/Execution: `t close -> t+1 raw_open`\n"
        "- Holdout: `LOCKED`\n"
        f"- Active strategies: `{len(config['strategies'])}`\n\n"
        "## 全路径结果\n\n" + _markdown_table(table) + "\n\n"
        "## Validation 初筛\n\n"
        "以下仅是机械初筛，不是投资结论：Validation 同时跑赢两个基准且 Sharpe 为正。\n\n"
        + (_markdown_table(supported[["strategy", "total_return", "sharpe_ratio", "excess_vs_primary", "excess_vs_secondary"]])
           if len(supported) else "没有策略通过该机械初筛。")
        + "\n\n## 滚动窗口摘要\n\n" + _markdown_table(rolling_summary)
        + "\n\n## 调仓日敏感性摘要\n\n" + _markdown_table(schedule_summary)
        + "\n\n## 参数敏感性摘要\n\n" + _markdown_table(parameter_summary)
        + "\n\n## 市场状态\n\n" + _markdown_table(regime)
        + "\n\n## 解释边界\n\n"
        "本报告不能证明未来可交易性。10 只 ETF universe、研究成本模型和有限 Validation 长度仍构成主要限制；"
        "价值、事件、可转债、CTA、期权和高频策略因数据或交易机制不匹配而未纳入。\n"
    )


def _markdown_table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "无可用记录。"
    columns = [str(column) for column in frame.columns]
    rows = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for values in frame.itertuples(index=False, name=None):
        rows.append("| " + " | ".join(str(value) for value in values) + " |")
    return "\n".join(rows)
