from __future__ import annotations

import argparse

from quant_lab.data.research_config import ResearchDataConfig
from quant_lab.data.research_pipeline import ResearchDataPipeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/research/etf_rotation_v1.json")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--force-rebuild", action="store_true")
    parser.add_argument("--processed-root")
    parser.add_argument("--run-root")
    parser.add_argument("--tmp-root")
    args = parser.parse_args()
    config = ResearchDataConfig.from_file(args.config)
    dataset = ResearchDataPipeline(
        config,
        processed_root_override=args.processed_root,
        run_root_override=args.run_root,
        tmp_root_override=args.tmp_root,
    ).run(
        refresh=args.refresh, offline=args.offline, force_rebuild=args.force_rebuild
    )
    print(f"dataset_name={config.name}")
    print(f"dataset_id={dataset.dataset_id}")
    print(f"content_hash={dataset.content_hash}")
    print(f"status={dataset.quality['status']}")
    print(f"cache_type={dataset.cache_type}")
    print(f"rows={len(dataset.panel)} symbols={dataset.panel['symbol'].nunique()}")
    print(f"dataset={dataset.directory}")
    print(f"run_report={dataset.run_report_path}")


if __name__ == "__main__":
    main()
