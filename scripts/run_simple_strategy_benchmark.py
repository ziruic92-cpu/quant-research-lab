from __future__ import annotations

import argparse

from quant_lab.research.simple_strategy_benchmark import run_simple_strategy_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(description="Run pre-registered simple ETF strategy benchmark")
    parser.add_argument(
        "--config", default="configs/research/simple_strategy_benchmark_v1.json"
    )
    args = parser.parse_args()
    result = run_simple_strategy_benchmark(args.config)
    print(f"benchmark_id={result.benchmark_id}")
    print(f"output_dir={result.output_dir}")
    print(f"strategies={result.summary['strategy'].nunique()}")
    print(f"rows={len(result.summary)}")
    print("holdout_status=LOCKED")


if __name__ == "__main__":
    main()
