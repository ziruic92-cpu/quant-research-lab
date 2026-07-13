from __future__ import annotations

import argparse

from quant_lab.research.experiment import run_experiment


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/research/etf_momentum_trend_baseline.json")
    parser.add_argument("--split", required=True, choices=["development", "validation"])
    args = parser.parse_args()
    result = run_experiment(args.config, args.split)
    print(f"experiment_id={result.experiment_id}")
    print(f"split={args.split}")
    print(f"output={result.output_dir}")
    print(f"total_return={result.performance['total_return']:.8f}")
    print(f"sharpe_ratio={result.performance['sharpe_ratio']:.8f}")
    print("holdout_status=LOCKED")


if __name__ == "__main__":
    main()
