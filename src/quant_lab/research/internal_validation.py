from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from quant_lab.data.reliability import source_tree_hash, verify_manifest_files

from quant_lab.audit.account_gates import audit_account_outputs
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
from quant_lab.research.simple_strategy_benchmark import (
    _validate_config,
    _verify_frozen_identity,
)
from quant_lab.research.strategy_diagnostics import (
    comparative_path_metrics,
    comparative_regime_metrics,
    derive_vwap_execution_panel,
    expanding_validation_windows,
    monthly_start_horizons,
    rolling_comparative_metrics,
)


@dataclass(frozen=True)
class InternalValidationResult:
    validation_id: str
    output_dir: Path
    continuous_summary: pd.DataFrame


def run_internal_validation(
    config_path: str | Path = "configs/research/simple_strategy_benchmark_v1.json",
    *,
    project_root: str | Path = ".",
    output_root: str | Path = "outputs/research/simple_strategy_internal_validation_v1",
) -> InternalValidationResult:
    root = Path(project_root).resolve()
    config_file = Path(config_path)
    if not config_file.is_absolute():
        config_file = root / config_file
    config = json.loads(config_file.read_text(encoding="utf-8"))
    _validate_config(config)
    _validate_internal_config(config)

    dataset = root / DATASET
    freeze = json.loads((root / FREEZE_RECORD).read_text(encoding="utf-8"))
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    _verify_frozen_identity(config, freeze, manifest, dataset)
    panel = pd.read_csv(dataset / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    settings = config["internal_validation"]
    holdout_start = pd.Timestamp(config["splits"]["holdout"][0])
    continuous_start = pd.Timestamp(settings["continuous_start"])
    continuous_end = min(
        pd.Timestamp(settings["continuous_end"]),
        pd.Timestamp(config["splits"]["validation"][1]),
    )
    panel = panel.loc[panel["date"].between(continuous_start, continuous_end)].copy()
    if panel.empty or panel["date"].max() >= holdout_start:
        raise RuntimeError("locked holdout entered internal validation")

    event_book_path = root / config["corporate_action_event_book"]
    source_files = [
        root / "src/quant_lab/research/internal_validation.py",
        root / "src/quant_lab/research/strategy_diagnostics.py",
        root / "src/quant_lab/research/simple_strategies.py",
        root / "src/quant_lab/backtest/engine.py",
    ]
    validation_hash = sha256_bytes(canonical_json({
        "source_tree_hash": source_tree_hash(root),
        "config": config,
        "dataset": manifest["content_hash"],
        "event_book": sha256_file(event_book_path),
        "sources": {path.name: sha256_file(path) for path in source_files},
    }))
    validation_id = f"internal-validation-{validation_hash[:16]}"
    output_base = root / output_root
    target = output_base / validation_id
    if (target / "_SUCCESS").is_file():
        verify_manifest_files(target, json.loads((target / 'validation_manifest.json').read_text(encoding='utf-8')))
        return InternalValidationResult(
            validation_id, target, pd.read_csv(target / "continuous_summary.csv")
        )

    events = load_event_book(event_book_path)
    features = build_simple_strategy_features(panel, **config["feature_parameters"])
    list_dates = {str(row["symbol"]): row["list_date"] for row in manifest["universe"]}
    trading_dates = [pd.Timestamp(value) for value in sorted(panel["date"].unique())]
    base_rebalances = _rebalance_dates(trading_dates)
    account_config = _account_config(config)
    zero_cost_config = _account_config(config, zero_cost=True)
    stress_config = stress_account_config(config)
    primary, secondary = _run_benchmarks(
        panel, base_rebalances, config, account_config, events
    )
    benchmark_prices = panel.loc[
        panel["symbol"] == config["regime_definition"]["benchmark"],
        ["date", "adj_close"],
    ]
    vwap_panel, vwap_audit = derive_vwap_execution_panel(
        panel, price_tolerance=float(settings["vwap_price_tolerance"])
    )

    continuous_rows: list[dict] = []
    annual_rows: list[dict] = []
    rolling_frames: list[pd.DataFrame] = []
    regime_frames: list[pd.DataFrame] = []
    capture_frames: list[pd.DataFrame] = []
    execution_rows: list[dict] = []
    continuous_outputs: dict[str, dict] = {}
    strategy_signals: dict[str, list] = {}

    for strategy in config["strategies"]:
        strategy_name = str(strategy["name"])
        rankings, target_weights, targets = build_simple_strategy_targets(
            features,
            base_rebalances,
            strategy=strategy,
            list_dates=list_dates,
            minimum_average_amount_cny=config["minimum_average_amount_cny"],
            split_start=str(continuous_start.date()),
            split_end=str(continuous_end.date()),
        )
        signals = _signals_from_targets(targets)
        strategy_signals[strategy_name] = signals
        account = AccountBacktestEngine(account_config).run(panel, signals, events)
        zero_cost = AccountBacktestEngine(zero_cost_config).run(panel, signals, events)
        stress = AccountBacktestEngine(stress_config).run(panel, signals, events)
        vwap_account = AccountBacktestEngine(account_config).run(vwap_panel, signals, events)

        reference = replay_reference_ledger(
            account_config.initial_cash, account.trades, account.event_log, panel,
            event_book=[event.to_dict() for event in events],
        )
        reconciliation = reconcile_ledgers(account, reference)
        if reconciliation["status"] != "PASSED":
            raise RuntimeError(f"continuous reference ledger failed: {strategy_name}")
        audit_account_outputs(
            account.orders,
            account.trades,
            account.portfolio_history,
            account.event_log,
            primary.portfolio_history[["date", "nav"]],
        )
        metrics = comparative_path_metrics(
            account.portfolio_history,
            primary.portfolio_history,
            secondary.portfolio_history,
            zero_cost_history=zero_cost.portfolio_history,
            stress_history=stress.portfolio_history,
            trades=account.trades,
        )
        metrics.update({
            "strategy": strategy_name,
            "scope": "continuous_2018_2023",
            "reference_ledger_status": reconciliation["status"],
            "signal_count": len(signals),
            "fill_count": int(len(account.trades)),
        })
        continuous_rows.append(metrics)
        annual_rows.extend(_calendar_year_rows(
            strategy_name,
            account.portfolio_history,
            primary.portfolio_history,
            secondary.portfolio_history,
        ))
        rolling_frames.append(rolling_comparative_metrics(
            account.portfolio_history,
            primary.portfolio_history,
            secondary.portfolio_history,
            zero_cost_history=zero_cost.portfolio_history,
            stress_history=stress.portfolio_history,
            trades=account.trades,
            windows=config["rolling_windows"],
        ).assign(strategy=strategy_name))
        classified, regime, capture = comparative_regime_metrics(
            account.portfolio_history,
            primary.portfolio_history,
            benchmark_prices,
            lookback=config["regime_definition"]["lookback"],
            bull_threshold=config["regime_definition"]["bull_threshold"],
            bear_threshold=config["regime_definition"]["bear_threshold"],
        )
        regime_frames.append(regime.assign(strategy=strategy_name))
        capture_frames.append(capture.assign(strategy=strategy_name))
        execution_rows.append({
            "strategy": strategy_name,
            "open_total_return": metrics["total_return"],
            "vwap_total_return": float(vwap_account.portfolio_history["nav"].iloc[-1] - 1.0),
            "vwap_minus_open": float(
                vwap_account.portfolio_history["nav"].iloc[-1]
                - account.portfolio_history["nav"].iloc[-1]
            ),
            "open_fill_count": int(len(account.trades)),
            "vwap_fill_count": int(len(vwap_account.trades)),
            "invalid_vwap_market_rows": vwap_audit["invalid_vwap_rows"],
            "execution_note": "same signals; amount/volume daily VWAP substituted only for t+1 execution",
        })
        continuous_outputs[strategy_name] = {
            "account": account,
            "zero_cost": zero_cost,
            "stress": stress,
            "vwap": vwap_account,
            "rankings": rankings,
            "target_weights": target_weights,
            "classified": classified,
            "reconciliation": reconciliation,
        }

    fixed_horizon = _run_fixed_horizons(
        panel, strategy_signals, config, account_config, events
    )
    expanding = _run_expanding_windows(
        panel, strategy_signals, config, account_config, events
    )
    universe = _run_leave_one_out(
        panel, features, list_dates, config, account_config, events
    )

    continuous = pd.DataFrame(continuous_rows)
    annual = pd.DataFrame(annual_rows)
    rolling = pd.concat(rolling_frames, ignore_index=True)
    regime = pd.concat(regime_frames, ignore_index=True)
    capture = pd.concat(capture_frames, ignore_index=True)
    execution = pd.DataFrame(execution_rows)
    report = _build_report(continuous, rolling, fixed_horizon, expanding, regime, capture, universe, execution)

    output_base.mkdir(parents=True, exist_ok=True)
    with atomic_directory(target, output_base / ".tmp") as temp:
        write_json(temp / "resolved_config.json", config)
        write_json(temp / "dataset_identity.json", {
            "dataset_id": manifest["dataset_id"],
            "content_hash": manifest["content_hash"],
            "event_book_sha256": sha256_file(event_book_path),
            "holdout_status": "LOCKED",
            "maximum_strategy_output_date": str(panel["date"].max().date()),
        })
        write_json(temp / "vwap_data_audit.json", vwap_audit)
        continuous.to_csv(temp / "continuous_summary.csv", index=False, float_format="%.12g")
        annual.to_csv(temp / "annual_comparative_metrics.csv", index=False, float_format="%.12g")
        rolling.to_csv(temp / "rolling_comparative_metrics.csv", index=False, float_format="%.12g")
        fixed_horizon.to_csv(temp / "monthly_start_fixed_horizons.csv", index=False, float_format="%.12g")
        expanding.to_csv(temp / "expanding_window_validation.csv", index=False, float_format="%.12g")
        regime.to_csv(temp / "regime_comparative_metrics.csv", index=False, float_format="%.12g")
        capture.to_csv(temp / "market_capture_metrics.csv", index=False, float_format="%.12g")
        universe.to_csv(temp / "leave_one_out_universe_sensitivity.csv", index=False, float_format="%.12g")
        execution.to_csv(temp / "execution_open_vs_vwap.csv", index=False, float_format="%.12g")
        _cash_benchmark(panel).to_csv(temp / "cash_benchmark.csv", index=False)
        (temp / "research_report.md").write_text(report, encoding="utf-8")
        for strategy_name, payload in continuous_outputs.items():
            strategy_dir = temp / "strategies" / strategy_name
            strategy_dir.mkdir(parents=True, exist_ok=True)
            write_json(strategy_dir / "reference_ledger_reconciliation.json", payload["reconciliation"])
            payload["account"].portfolio_history.to_parquet(strategy_dir / "nav_daily.parquet", index=False)
            payload["account"].trades.to_csv(strategy_dir / "fills.csv", index=False)
            payload["account"].orders.to_csv(strategy_dir / "orders.csv", index=False)
            payload["zero_cost"].portfolio_history.to_parquet(strategy_dir / "zero_cost_nav.parquet", index=False)
            payload["stress"].portfolio_history.to_parquet(strategy_dir / "stress_nav.parquet", index=False)
            payload["vwap"].portfolio_history.to_parquet(strategy_dir / "vwap_nav.parquet", index=False)
        write_json(temp / "validation_manifest.json", {
            "validation_id": validation_id,
            "validation_hash": validation_hash,
            "dataset_id": manifest["dataset_id"],
            "strategies": [row["name"] for row in config["strategies"]],
            "holdout_status": "LOCKED",
            "maximum_strategy_output_date": str(panel["date"].max().date()),
            "conclusion_scope": "INTERNAL TIME ROBUSTNESS; NOT FINAL HOLDOUT VALIDATION",
        })
        (temp / "_SUCCESS").write_text("internal time robustness completed\n", encoding="ascii")
    return InternalValidationResult(validation_id, target, continuous)


def _validate_internal_config(config: dict) -> None:
    settings = config.get("internal_validation")
    if not settings:
        raise ValueError("internal_validation settings are required")
    if config["rolling_windows"].get("36m") != 756:
        raise ValueError("36m rolling window must be frozen at 756 sessions")
    if list(settings["monthly_start_horizons_years"]) != [1, 2, 3]:
        raise ValueError("fixed horizons must be 1/2/3 years")
    if list(settings["expanding_validation_years"]) != [2020, 2021, 2022, 2023]:
        raise ValueError("expanding validation years must be 2020-2023")
    if float(settings["cash_benchmark_daily_return"]) != 0.0:
        raise ValueError("cash benchmark must match frozen risk-free rate zero")


def _rebalance_dates(trading_dates) -> list[pd.Timestamp]:
    dates = [pd.Timestamp(value) for value in sorted(pd.to_datetime(trading_dates).unique())]
    return [value for value in weekly_last_trading_dates(dates) if value < dates[-1]]


def _run_benchmarks(panel, rebalances, config, account_config, events):
    symbol = config["benchmarks"]["primary"]
    primary_panel = panel.loc[panel["symbol"] == symbol].copy()
    primary_signals = _primary_benchmark_signals(
        panel,
        symbol,
        config["account"]["liquidity_lookback"],
        config["benchmarks"]["primary_initial_target_weight"],
    )
    primary = AccountBacktestEngine(account_config).run(primary_panel, primary_signals, events)
    secondary = AccountBacktestEngine(account_config).run(
        panel, _secondary_benchmark_signals(panel, rebalances), events
    )
    return primary, secondary


def _signals_in_window(signals, start, end):
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    return [signal for signal in signals if start_ts <= pd.Timestamp(signal.date) <= end_ts]


def _run_fixed_horizons(panel, strategy_signals, config, account_config, events) -> pd.DataFrame:
    windows = monthly_start_horizons(
        list(panel["date"].unique()),
        tuple(int(value) for value in config["internal_validation"]["monthly_start_horizons_years"]),
    )
    rows = []
    benchmark_cache = {}
    for window in windows.itertuples(index=False):
        key = (window.start_date, window.end_date)
        account_panel = panel.loc[panel["date"].between(window.start_date, window.end_date)].copy()
        rebalances = _rebalance_dates(account_panel["date"].unique())
        benchmark_cache[key] = _run_benchmarks(
            account_panel, rebalances, config, account_config, events
        )
        primary, secondary = benchmark_cache[key]
        for strategy_name, signals in strategy_signals.items():
            account = AccountBacktestEngine(account_config).run(
                account_panel, _signals_in_window(signals, *key), events
            )
            metrics = comparative_path_metrics(
                account.portfolio_history,
                primary.portfolio_history,
                secondary.portfolio_history,
                trades=account.trades,
            )
            metrics.update({
                "strategy": strategy_name,
                "horizon_years": int(window.horizon_years),
                "window_start": window.start_date,
                "window_end": window.end_date,
            })
            rows.append(metrics)
    return pd.DataFrame(rows)


def _run_expanding_windows(panel, strategy_signals, config, account_config, events) -> pd.DataFrame:
    years = tuple(int(value) for value in config["internal_validation"]["expanding_validation_years"])
    folds = expanding_validation_windows(pd.Timestamp(panel["date"].min()).year, years)
    rows = []
    for fold in folds.itertuples(index=False):
        account_panel = panel.loc[
            panel["date"].between(fold.validation_start, fold.validation_end)
        ].copy()
        rebalances = _rebalance_dates(account_panel["date"].unique())
        primary, secondary = _run_benchmarks(
            account_panel, rebalances, config, account_config, events
        )
        for strategy_name, signals in strategy_signals.items():
            account = AccountBacktestEngine(account_config).run(
                account_panel,
                _signals_in_window(signals, fold.validation_start, fold.validation_end),
                events,
            )
            metrics = comparative_path_metrics(
                account.portfolio_history,
                primary.portfolio_history,
                secondary.portfolio_history,
                trades=account.trades,
            )
            metrics.update({
                "strategy": strategy_name,
                "training_start": fold.training_start,
                "training_end": fold.training_end,
                "validation_year": int(fold.validation_year),
                "interpretation": "fixed-rule expanding-origin audit; no parameter refit",
            })
            rows.append(metrics)
    return pd.DataFrame(rows)


def _run_leave_one_out(panel, features, list_dates, config, account_config, events) -> pd.DataFrame:
    rows = []
    start, end = panel["date"].min(), panel["date"].max()
    for removed_symbol in sorted(panel["symbol"].unique()):
        reduced_panel = panel.loc[panel["symbol"] != removed_symbol].copy()
        reduced_features = features.loc[features["symbol"] != removed_symbol].copy()
        rebalances = _rebalance_dates(reduced_panel["date"].unique())
        for strategy in config["strategies"]:
            _, _, targets = build_simple_strategy_targets(
                reduced_features,
                rebalances,
                strategy=strategy,
                list_dates=list_dates,
                minimum_average_amount_cny=config["minimum_average_amount_cny"],
                split_start=str(pd.Timestamp(start).date()),
                split_end=str(pd.Timestamp(end).date()),
            )
            account = AccountBacktestEngine(account_config).run(
                reduced_panel, _signals_from_targets(targets), events
            )
            metrics = comparative_path_metrics(
                account.portfolio_history,
                _cash_history(account.portfolio_history),
                trades=account.trades,
            )
            rows.append({
                "strategy": strategy["name"],
                "removed_symbol": removed_symbol,
                "total_return": metrics["total_return"],
                "cagr": metrics["annualized_return"],
                "sharpe_ratio": metrics["sharpe_ratio"],
                "maximum_drawdown": metrics["maximum_drawdown"],
                "calmar_ratio": metrics["calmar_ratio"],
                "turnover": metrics["turnover"],
            })
    return pd.DataFrame(rows)


def _calendar_year_rows(strategy_name, history, primary, secondary) -> list[dict]:
    rows = []
    history_dates = pd.to_datetime(history["date"])
    for year in sorted(history_dates.dt.year.unique()):
        start, end = f"{int(year)}-01-01", f"{int(year)}-12-31"
        strategy_slice = history.loc[history_dates.between(start, end)].copy()
        primary_dates = pd.to_datetime(primary["date"])
        secondary_dates = pd.to_datetime(secondary["date"])
        metrics = comparative_path_metrics(
            strategy_slice,
            primary.loc[primary_dates.between(start, end)].copy(),
            secondary.loc[secondary_dates.between(start, end)].copy(),
        )
        metrics.update({"strategy": strategy_name, "year": int(year)})
        rows.append(metrics)
    return rows


def _cash_history(history: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime(history["date"]),
        "daily_return": 0.0,
        "nav": 1.0,
    })


def _cash_benchmark(panel: pd.DataFrame) -> pd.DataFrame:
    dates = pd.Series(sorted(pd.to_datetime(panel["date"].unique())))
    return pd.DataFrame({"date": dates, "daily_return": 0.0, "nav": 1.0})


def _build_report(continuous, rolling, fixed, expanding, regime, capture, universe, execution) -> str:
    rolling_summary = rolling.groupby(["strategy", "window"]).agg(
        windows=("total_return", "size"),
        median_return=("total_return", "median"),
        minimum_return=("total_return", "min"),
        positive_rate=("beat_cash", "mean"),
        beat_primary_rate=("beat_primary", "mean"),
        beat_secondary_rate=("beat_secondary", "mean"),
        median_calmar=("calmar_ratio", "median"),
        median_cost_drag=("cost_drag", "median"),
    ).reset_index()
    fixed_summary = fixed.groupby(["strategy", "horizon_years"]).agg(
        starts=("total_return", "size"),
        median_return=("total_return", "median"),
        minimum_return=("total_return", "min"),
        positive_rate=("beat_cash", "mean"),
        beat_primary_rate=("beat_primary", "mean"),
        beat_secondary_rate=("beat_secondary", "mean"),
    ).reset_index()
    universe_summary = universe.groupby("strategy")["total_return"].agg(
        minimum="min", median="median", maximum="max"
    ).reset_index()
    return (
        "# 简单 ETF 策略内部时间稳健性补全报告\n\n"
        "- Scope: `2018-01-02` to `2023-12-29`\n"
        "- Holdout: `LOCKED / NOT RUN`\n"
        "- Account: continuous path for main evidence; fresh cash for every monthly start\n"
        "- Cash benchmark: zero daily return, consistent with frozen risk-free rate\n"
        "- Conclusion scope: internal validation only, not final Holdout validation\n\n"
        "## 连续路径\n\n" + _markdown_table(continuous) +
        "\n\n## 12/24/36 月滚动摘要\n\n" + _markdown_table(rolling_summary) +
        "\n\n## 每月新起点 1/2/3 年摘要\n\n" + _markdown_table(fixed_summary) +
        "\n\n## 扩展窗口\n\n" + _markdown_table(expanding) +
        "\n\n## 市场状态相对表现\n\n" + _markdown_table(regime) +
        "\n\n## 上涨/下跌捕获率\n\n" + _markdown_table(capture) +
        "\n\n## 删除单只 ETF\n\n" + _markdown_table(universe_summary) +
        "\n\n## 次日开盘与次日 VWAP\n\n" + _markdown_table(execution) +
        "\n\n## 解释边界\n\n"
        "本报告补齐内部时间稳健性，不打开 2024 年后的 Holdout。VWAP 使用正式数据中的 "
        "`amount / volume` 作为次日全日均价反事实，不能代表可保证成交价格。\n"
    )


def _markdown_table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "无可用记录。"
    display = frame.copy()
    for column in display.select_dtypes(include="number").columns:
        display[column] = display[column].map(lambda value: f"{float(value):.6f}")
    columns = [str(column) for column in display.columns]
    rows = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    rows.extend(
        "| " + " | ".join(str(value) for value in values) + " |"
        for values in display.itertuples(index=False, name=None)
    )
    return "\n".join(rows)
