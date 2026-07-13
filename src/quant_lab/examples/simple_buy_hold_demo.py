from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from quant_lab.backtest.benchmark import benchmark_nav, compare_with_benchmark
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction


DATASET = Path(
    "data/processed/etf_daily/request=4bf1e0b7ace8339a/dataset=791e013f517c3f0b"
)


def run_demo(config_path: str | Path, output_dir: str | Path) -> dict[str, object]:
    config = AccountBacktestConfig.from_file(config_path)
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    expected_hash = "791e013f517c3f0b05a6af5d4e69a1008f8eb339d5a03266702badd6525a56c5"
    if manifest["dataset_id"] != "791e013f517c3f0b" or manifest["content_hash"] != expected_hash:
        raise RuntimeError("Phase 1B dataset identity changed")
    panel = pd.read_csv(DATASET / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
    dates = sorted(panel["date"].unique())
    signals = [
        Signal(pd.Timestamp(dates[0]).date(), config.benchmark, 1.0, SignalAction.BUY),
        Signal(pd.Timestamp(dates[-2]).date(), config.benchmark, 0.0, SignalAction.SELL),
    ]
    result = AccountBacktestEngine(config).run(panel, signals)
    benchmark = benchmark_nav(panel, config.benchmark)
    comparison = compare_with_benchmark(result.portfolio_history, benchmark)

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    result.portfolio_history.to_csv(output / "portfolio_history.csv", index=False, float_format="%.12g")
    result.trades.to_csv(output / "trades.csv", index=False, float_format="%.12g")
    result.orders.to_csv(output / "orders.csv", index=False)
    comparison.to_csv(output / "benchmark_comparison.csv", index=False, float_format="%.12g")
    (output / "performance_metrics.json").write_text(
        json.dumps(result.metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    excess_return = float(comparison["excess_return"].iloc[-1])
    report = f"""# Simple Buy-Hold Account Backtest

## Backtest Configuration

- Dataset ID: `{manifest['dataset_id']}`
- Dataset content hash: `{manifest['content_hash']}`
- Symbol: `{config.benchmark}`
- Execution rule: `{config.execution_rule}`
- Commission rate: `{config.commission_rate}`
- Slippage: `{config.slippage_bps} bps`

## Initial Capital

`{config.initial_cash:.2f} CNY`

## Trade Summary

- Signals: {len(signals)}
- Orders: {len(result.orders)}
- Fills: {len(result.trades)}
- Rejected orders: {(result.orders['status'] == 'REJECTED').sum()}

## Performance Metrics

```json
{json.dumps(result.metrics, ensure_ascii=False, indent=2)}
```

## Benchmark Comparison

- Benchmark: `{config.benchmark}` adjusted-close NAV
- Final strategy NAV: `{comparison['strategy_nav'].iloc[-1]:.6f}`
- Final benchmark NAV: `{comparison['benchmark_nav'].iloc[-1]:.6f}`
- Final excess return: `{excess_return:.6%}`

## NAV File Path

`{(output / 'portfolio_history.csv').resolve()}`
"""
    (output / "research_report.md").write_text(report, encoding="utf-8")
    return {
        "result": result,
        "benchmark": comparison,
        "output_dir": output.resolve(),
        "excess_return": excess_return,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/backtest/backtest_demo.yaml")
    parser.add_argument("--output", default="outputs/account_backtest_demo")
    args = parser.parse_args()
    run = run_demo(args.config, args.output)
    result = run["result"]
    print("Phase 2A simple buy-hold demo")
    print("dataset_id=791e013f517c3f0b")
    print("execution_rule=t_plus_1_raw_open")
    print(f"trades={len(result.trades)} orders={len(result.orders)}")
    print(f"final_nav={result.portfolio_history['nav'].iloc[-1]:.6f}")
    print(f"output_dir={run['output_dir']}")


if __name__ == "__main__":
    main()
