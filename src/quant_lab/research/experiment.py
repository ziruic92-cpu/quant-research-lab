from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json
from quant_lab.research.diagnostics import factor_diagnostics
from quant_lab.research.eligibility import evaluate_eligibility
from quant_lab.research.features import build_momentum_trend_features
from quant_lab.research.rebalance import weekly_last_trading_dates
from quant_lab.strategies.etf_momentum_trend import rank_and_build_targets


DATASET = Path("data/research/etf_rotation_v1/processed/request=7389ca5cff9e5b64/dataset=38cc7be1392c33c1")
FREEZE_RECORD = Path("artifacts/diagnostics/research_data_date_mismatch/phase3a_freeze_record.json")


@dataclass(frozen=True)
class ExperimentResult:
    experiment_id: str
    output_dir: Path
    performance: dict


def load_frozen_dataset(project_root: Path, split_end: str) -> tuple[pd.DataFrame, dict]:
    from quant_lab.data.reliability import verify_manifest_files
    if pd.Timestamp(split_end) >= pd.Timestamp("2024-01-01"):
        raise ValueError("ordinary research cannot enter locked holdout")
    dataset = project_root / DATASET
    freeze = json.loads((project_root / FREEZE_RECORD).read_text(encoding="utf-8"))
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    verify_manifest_files(dataset, manifest)
    if freeze["status"] != "PASSED" or freeze["dataset_id"] != manifest["dataset_id"]:
        raise RuntimeError("Phase 3A freeze record does not match dataset")
    if freeze["content_hash"] != manifest["content_hash"]:
        raise RuntimeError("Phase 3A content hash changed")
    if not (dataset / "_SUCCESS").is_file() or (dataset / "FAILED").exists():
        raise RuntimeError("Phase 3A dataset publication markers are invalid")
    panel = pd.read_csv(dataset / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    panel = panel.loc[panel["date"] <= pd.Timestamp(split_end)].copy()
    return panel, manifest


def run_experiment(
    config_path: str | Path,
    split_name: str,
    *,
    project_root: str | Path = ".",
    output_root: str | Path = "outputs/research/etf_momentum_trend_v1",
) -> ExperimentResult:
    root = Path(project_root).resolve()
    config_path = (root / config_path).resolve() if not Path(config_path).is_absolute() else Path(config_path)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if split_name not in {"development", "validation"}:
        raise ValueError("Phase 3B permits only development and validation")
    split_start, split_end = config["splits"][split_name]
    if pd.Timestamp(split_end) >= pd.Timestamp(config["splits"]["holdout"][0]):
        raise ValueError("Phase 3B split overlaps locked holdout")
    panel, dataset_manifest = load_frozen_dataset(root, split_end)
    if dataset_manifest["dataset_id"] != config["phase3a_dataset_id"] or dataset_manifest["content_hash"] != config["phase3a_content_hash"]:
        raise RuntimeError("baseline config dataset identity mismatch")

    resolved = {**config, "active_split": split_name, "split_start": split_start, "split_end": split_end}
    experiment_hash = sha256_bytes(canonical_json({"config": resolved, "dataset": dataset_manifest["content_hash"]}))
    experiment_id = f"{split_name}-{experiment_hash[:16]}"
    output_base = root / output_root
    target = output_base / experiment_id
    holdout_lock = {
        "holdout_start": config["splits"]["holdout"][0], "holdout_end": config["splits"]["holdout"][1],
        "status": "LOCKED", "phase_allowed_to_open": "Phase 3C",
        "phase3a_dataset_id": dataset_manifest["dataset_id"],
        "phase3a_content_hash": dataset_manifest["content_hash"],
    }
    output_base.mkdir(parents=True, exist_ok=True)
    write_json(output_base / "holdout_lock.json", holdout_lock)
    if (target / "_SUCCESS").is_file():
        performance = json.loads((target / "performance.json").read_text(encoding="utf-8"))
        return ExperimentResult(experiment_id, target, performance)

    try:
        features = build_momentum_trend_features(
            panel, momentum_lookback=config["momentum_lookback"], momentum_skip=config["momentum_skip"],
            trend_lookback=config["trend_lookback"], liquidity_lookback=config["liquidity_lookback"],
        )
        list_dates = {str(row["symbol"]): row["list_date"] for row in dataset_manifest["universe"]}
        eligibility = evaluate_eligibility(
            features, list_dates=list_dates, trend_lookback=config["trend_lookback"],
            minimum_average_amount_cny=config["minimum_average_amount_cny"],
            split_start=split_start, split_end=split_end,
        )
        split_dates = sorted(eligibility["date"].unique())
        rebalance_dates = [date for date in weekly_last_trading_dates(split_dates) if date < pd.Timestamp(split_dates[-1])]
        rankings, target_weights, targets = rank_and_build_targets(
            eligibility, rebalance_dates, top_n=config["top_n"]
        )
        signals = []
        for target_portfolio in targets:
            for action in (SignalAction.SELL, SignalAction.BUY):
                for symbol, weight in sorted(target_portfolio.weights.items()):
                    signals.append(Signal(target_portfolio.decision_date.date(), symbol, weight, action))

        account = config["account"]
        account_config = AccountBacktestConfig(
            initial_cash=account["initial_cash"], commission_rate=account["commission_rate"],
            slippage_bps=account["slippage_bps"], benchmark=config["benchmarks"]["primary"],
            execution_rule=config["execution_rule"], periods_per_year=account["periods_per_year"],
            apply_corporate_actions=bool(config["apply_corporate_actions"]),
        )
        account_panel = panel.loc[panel["date"].between(pd.Timestamp(split_start), pd.Timestamp(split_end))].copy()
        result = AccountBacktestEngine(account_config).run(account_panel, signals)
        ic, ic_summary = factor_diagnostics(eligibility, rebalance_dates, top_n=config["top_n"])
        benchmarks = _benchmarks(account_panel, result.portfolio_history, config["benchmarks"]["primary"])
        tracking = _tracking_difference(target_weights, result.positions_daily, result.portfolio_history)
        performance = _performance(
            result.portfolio_history, result.trades, result.orders, result.positions_daily,
            benchmarks, len(rebalance_dates), account_config,
        )
        performance.update({
            "split": split_name, "split_start": split_start, "split_end": split_end,
            "signal_count": len(signals), "eligible_observations": int(eligibility["eligible"].sum()),
            "mean_eligible_symbols": float(eligibility.groupby("date")["eligible"].sum().mean()),
            "mean_target_tracking_difference": float(tracking["total_absolute_weight_difference"].mean()) if len(tracking) else 0.0,
            "max_target_tracking_difference": float(tracking["total_absolute_weight_difference"].max()) if len(tracking) else 0.0,
        })

        with atomic_directory(target, output_base / ".tmp") as temp:
            write_json(temp / "resolved_config.json", resolved)
            write_json(temp / "dataset_identity.json", {
                "dataset_id": dataset_manifest["dataset_id"], "content_hash": dataset_manifest["content_hash"],
                "dataset_path": str((root / DATASET).resolve()),
            })
            write_json(temp / "holdout_lock.json", holdout_lock)
            eligibility.to_parquet(temp / "eligibility_daily.parquet", index=False)
            feature_columns = ["date", "symbol", "adj_close", "amount", "momentum_60_5", "sma_120", "average_amount_20"]
            features.loc[features["date"].between(pd.Timestamp(split_start), pd.Timestamp(split_end)), feature_columns].to_parquet(
                temp / "features_daily.parquet", index=False
            )
            pd.DataFrame({"date": rebalance_dates}).to_csv(temp / "rebalance_dates.csv", index=False)
            rankings.to_csv(temp / "rankings.csv", index=False, float_format="%.12g")
            target_weights.to_csv(temp / "target_weights.csv", index=False, float_format="%.12g")
            tracking.to_csv(temp / "tracking_difference.csv", index=False, float_format="%.12g")
            pd.DataFrame([{"date": s.date, "symbol": s.symbol, "target_weight": s.target_weight, "action": s.action.value} for s in signals]).to_csv(
                temp / "signals.csv", index=False
            )
            result.orders.to_csv(temp / "orders.csv", index=False)
            result.trades.to_csv(temp / "fills.csv", index=False, float_format="%.12g")
            result.orders.loc[result.orders["status"] == "REJECTED"].to_csv(temp / "rejected_orders.csv", index=False)
            result.positions_daily.to_parquet(temp / "positions_daily.parquet", index=False)
            result.cash_ledger.to_parquet(temp / "cash_ledger.parquet", index=False)
            result.corporate_actions.to_csv(temp / "corporate_actions.csv", index=False, float_format="%.12g")
            result.portfolio_history.to_parquet(temp / "nav_daily.parquet", index=False)
            ic.to_csv(temp / "factor_ic.csv", index=False, float_format="%.12g")
            write_json(temp / "factor_diagnostics.json", ic_summary)
            benchmarks.to_csv(temp / "benchmark_comparison.csv", index=False, float_format="%.12g")
            write_json(temp / "performance.json", performance)
            (temp / "research_report.md").write_text(_split_report(resolved, performance, ic_summary), encoding="utf-8")
            files = [path for path in temp.iterdir() if path.is_file()]
            manifest = {
                "experiment_id": experiment_id, "experiment_hash": experiment_hash,
                "strategy_name": config["strategy_name"], "strategy_version": config["strategy_version"],
                "split": split_name, "holdout_status": "LOCKED", "dataset_id": dataset_manifest["dataset_id"],
                "dataset_content_hash": dataset_manifest["content_hash"],
                "files": [{"path": path.name, "sha256": sha256_file(path), "size_bytes": path.stat().st_size} for path in sorted(files)],
            }
            write_json(temp / "experiment_manifest.json", manifest)
        return ExperimentResult(experiment_id, target, performance)
    except Exception as exc:
        failed = output_base / f"{experiment_id}.failed-{uuid4().hex[:8]}"
        failed.mkdir(parents=True, exist_ok=False)
        write_json(failed / "failure.json", {"stage": "phase3b_experiment", "type": type(exc).__name__, "error": str(exc)})
        (failed / "FAILED").write_text("failed\n", encoding="ascii")
        raise


def _benchmarks(panel: pd.DataFrame, history: pd.DataFrame, primary_symbol: str) -> pd.DataFrame:
    dates = history[["date", "nav"]].copy().rename(columns={"nav": "strategy_nav"})
    primary = panel.loc[panel["symbol"] == primary_symbol, ["date", "adj_close"]].sort_values("date")
    primary["primary_benchmark_nav"] = primary["adj_close"] / primary["adj_close"].iloc[0]
    returns = panel.sort_values(["symbol", "date"]).copy()
    returns["ret"] = returns.groupby("symbol")["adj_close"].pct_change()
    secondary = returns.groupby("date")["ret"].mean().reindex(pd.to_datetime(dates["date"])).fillna(0.0)
    secondary_nav = (1.0 + secondary).cumprod()
    out = dates.merge(primary[["date", "primary_benchmark_nav"]], on="date", how="left")
    out["secondary_benchmark_nav"] = out["date"].map(secondary_nav)
    if out[["primary_benchmark_nav", "secondary_benchmark_nav"]].isna().any().any():
        raise ValueError("benchmark alignment failed")
    return out


def _tracking_difference(target_weights, positions, history):
    if target_weights.empty:
        return pd.DataFrame(columns=["decision_date", "execution_date", "asset_weight_difference",
                                     "cash_weight_difference", "total_absolute_weight_difference"])
    dates = sorted(pd.to_datetime(history["date"]).unique())
    next_date = {dates[i]: dates[i + 1] for i in range(len(dates) - 1)}
    actual = positions.copy()
    if not actual.empty:
        actual["date"] = pd.to_datetime(actual["date"])
    history_indexed = history.copy()
    history_indexed["date"] = pd.to_datetime(history_indexed["date"])
    history_indexed = history_indexed.set_index("date")
    rows = []
    for decision, target in target_weights.groupby("date"):
        decision = pd.Timestamp(decision)
        execution = next_date.get(decision)
        if execution is None:
            continue
        target_map = target.set_index("symbol")["target_weight"].astype(float).to_dict()
        actual_map = (
            actual.loc[actual["date"] == execution].set_index("symbol")["weight"].astype(float).to_dict()
            if not actual.empty else {}
        )
        symbols = set(target_map) | set(actual_map)
        asset_difference = sum(abs(target_map.get(symbol, 0.0) - actual_map.get(symbol, 0.0)) for symbol in symbols)
        target_cash = 1.0 - sum(target_map.values())
        actual_cash = float(history_indexed.loc[execution, "cash"] / history_indexed.loc[execution, "total_asset"])
        cash_difference = abs(target_cash - actual_cash)
        rows.append({
            "decision_date": decision, "execution_date": execution,
            "asset_weight_difference": asset_difference, "cash_weight_difference": cash_difference,
            "total_absolute_weight_difference": asset_difference + cash_difference,
        })
    return pd.DataFrame(rows)


def _performance(history, trades, orders, positions, benchmarks, rebalance_count, config):
    returns = history["daily_return"].astype(float)
    nav = history["nav"].astype(float)
    active = returns.iloc[1:]
    years = max((pd.Timestamp(history["date"].iloc[-1]) - pd.Timestamp(history["date"].iloc[0])).days / 365.25, 1 / 252)
    total_return = float(nav.iloc[-1] - 1.0)
    cagr = float((nav.iloc[-1] / nav.iloc[0]) ** (1 / years) - 1.0)
    vol = float(active.std(ddof=1) * math.sqrt(config.periods_per_year)) if len(active) > 1 else 0.0
    sharpe = float(active.mean() / active.std(ddof=1) * math.sqrt(config.periods_per_year)) if active.std(ddof=1) > 0 else float("nan")
    downside = active.loc[active < 0]
    downside_dev = float(np.sqrt((downside ** 2).mean())) if len(downside) else 0.0
    sortino = float(active.mean() / downside_dev * math.sqrt(config.periods_per_year)) if downside_dev > 0 else float("nan")
    drawdown = nav / nav.cummax() - 1.0
    duration = _max_drawdown_duration(drawdown)
    monthly = history.set_index("date")["nav"].resample("ME").last().pct_change().dropna()
    total_commission = float(trades["commission"].sum()) if len(trades) else 0.0
    total_slippage = float(trades["slippage"].sum()) if len(trades) else 0.0
    primary_return = float(benchmarks["primary_benchmark_nav"].iloc[-1] - 1.0)
    strategy_daily = benchmarks["strategy_nav"].pct_change().fillna(0.0)
    benchmark_daily = benchmarks["primary_benchmark_nav"].pct_change().fillna(0.0)
    active_daily = strategy_daily - benchmark_daily
    tracking_error = float(active_daily.std(ddof=1) * math.sqrt(config.periods_per_year))
    info_ratio = float(active_daily.mean() / active_daily.std(ddof=1) * math.sqrt(config.periods_per_year)) if active_daily.std(ddof=1) > 0 else float("nan")
    invested = history["market_value"] / history["total_asset"]
    average_holding = _average_holding_period(positions, history["date"])
    traded_notional = float((trades["price"] * trades["quantity"]).sum()) if len(trades) else 0.0
    return {
        "total_return": total_return, "cagr": cagr, "annual_volatility": vol,
        "sharpe_ratio": sharpe, "sortino_ratio": sortino, "maximum_drawdown": float(drawdown.min()),
        "drawdown_duration": duration, "calmar_ratio": cagr / abs(float(drawdown.min())) if drawdown.min() < 0 else float("nan"),
        "monthly_win_rate": float((monthly > 0).mean()) if len(monthly) else float("nan"),
        "turnover": traded_notional / float(history["total_asset"].mean()),
        "trade_count": int(len(trades)), "order_count": int(len(orders)),
        "rejected_order_count": int((orders["status"] == "REJECTED").sum()) if len(orders) else 0,
        "rebalance_count": int(rebalance_count), "average_holding_period": average_holding,
        "average_invested_exposure": float(invested.mean()), "average_cash_ratio": float((1.0 - invested).mean()),
        "total_commission": total_commission, "estimated_slippage_cost": total_slippage,
        "total_transaction_cost": total_commission + total_slippage,
        "cost_drag": (total_commission + total_slippage) / config.initial_cash,
        "benchmark_return": primary_return, "excess_return": total_return - primary_return,
        "tracking_error": tracking_error, "information_ratio": info_ratio,
        "secondary_benchmark_return": float(benchmarks["secondary_benchmark_nav"].iloc[-1] - 1.0),
    }


def _max_drawdown_duration(drawdown: pd.Series) -> int:
    longest = current = 0
    for value in drawdown:
        current = current + 1 if value < 0 else 0
        longest = max(longest, current)
    return int(longest)


def _average_holding_period(positions: pd.DataFrame, dates: pd.Series) -> float:
    if positions is None or positions.empty:
        return 0.0
    date_index = {pd.Timestamp(date): i for i, date in enumerate(pd.to_datetime(dates))}
    lengths = []
    for _, group in positions.loc[positions["shares"] > 0].groupby("symbol"):
        indices = sorted(date_index[pd.Timestamp(date)] for date in group["date"])
        if not indices:
            continue
        length = 1
        for left, right in zip(indices, indices[1:]):
            if right == left + 1:
                length += 1
            else:
                lengths.append(length)
                length = 1
        lengths.append(length)
    return float(np.mean(lengths)) if lengths else 0.0


def _split_report(config: dict, performance: dict, diagnostics: dict) -> str:
    return (
        f"# {config['strategy_name']} - {config['active_split']}\n\n"
        f"- Split: `{config['split_start']}` to `{config['split_end']}`\n"
        f"- Holdout: `LOCKED`\n"
        f"- Dataset: `{config['phase3a_dataset_id']}`\n"
        f"- Execution: `{config['execution_rule']}`\n\n"
        "## Performance\n\n```json\n" + json.dumps(performance, ensure_ascii=False, indent=2) +
        "\n```\n\n## Factor Diagnostics\n\n```json\n" + json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n```\n"
    )
