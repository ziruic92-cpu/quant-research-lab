from __future__ import annotations

import argparse

from quant_lab.research.internal_validation import run_internal_validation


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Complete 2018-2023 internal time-robustness validation without Holdout"
    )
    parser.add_argument(
        "--config", default="configs/research/simple_strategy_benchmark_v1.json"
    )
    args = parser.parse_args()
    result = run_internal_validation(args.config)
    print(f"validation_id={result.validation_id}")
    print(f"output_dir={result.output_dir}")
    print(f"strategies={result.continuous_summary['strategy'].nunique()}")
    print("holdout_status=LOCKED")


if __name__ == "__main__":
    main()
