from __future__ import annotations

import argparse

from quant_lab.research.phase4a_experiment import run_phase4a_experiment


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "validation"])
    parser.add_argument(
        "--config", default="configs/research/etf_momentum_trend_v1.1-audited.json"
    )
    args = parser.parse_args()
    result = run_phase4a_experiment(args.config, args.split)
    print(f"experiment_id={result.experiment_id}")
    print(f"output_dir={result.output_dir}")
    print(f"research_conclusion={result.performance['research_conclusion']}")


if __name__ == "__main__":
    main()
