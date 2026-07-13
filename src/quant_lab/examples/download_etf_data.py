from __future__ import annotations

import argparse
import logging
from pathlib import Path

from quant_lab.data.primary_config import load_primary_data_config
from quant_lab.data.primary_pipeline import TusharePrimaryPipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build an auditable A-share ETF daily-bar dataset.")
    parser.add_argument(
        "--config",
        default="configs/etf_data_phase1b.json",
        help="Phase 1B JSON configuration file.",
    )
    parser.add_argument("--refresh", action="store_true", help="Fetch source responses instead of using processed cache.")
    parser.add_argument("--offline", action="store_true", help="Forbid provider calls and rebuild only from raw snapshots.")
    parser.add_argument("--force-rebuild", action="store_true", help="Ignore processed cache and rebuild deterministically.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    config_path = Path(args.config).resolve()
    config = load_primary_data_config(config_path)
    project_root = config_path.parent.parent
    dataset = TusharePrimaryPipeline(config, project_root=project_root).run(
        refresh=args.refresh, offline=args.offline, force_rebuild=args.force_rebuild
    )
    print(f"dataset_id={dataset.dataset_id}")
    print(f"status={dataset.quality['status']}")
    print(f"cache_type={dataset.cache_type}")
    print(f"content_hash={dataset.content_hash}")
    print(f"rows={len(dataset.panel)} symbols={dataset.panel['symbol'].nunique()}")
    print(f"dataset={dataset.directory}")
    print(f"panel={dataset.directory / 'price_panel.csv'}")
    print(f"manifest={dataset.directory / 'manifest.json'}")
    print(f"quality={dataset.directory / 'quality_report.json'}")
    print(f"lineage={dataset.directory / 'lineage.json'}")
    print(f"run_report={dataset.run_report_path}")


if __name__ == "__main__":
    main()
