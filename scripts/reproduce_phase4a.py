from __future__ import annotations

import argparse
import json
import os
import socket
from pathlib import Path

from quant_lab.release import EXPERIMENT_IDS, directory_hash
from quant_lab.research.phase4a_experiment import run_phase4a_experiment


FROZEN_OUTPUT_ROOT = Path("outputs/research/etf_momentum_trend_v1.1-audited")
CONFIG = Path("configs/research/etf_momentum_trend_v1.1-audited.json")


def install_offline_guard(attempts: list[str]) -> None:
    def blocked_connect(sock, address):  # noqa: ARG001
        attempts.append(repr(address))
        raise RuntimeError(f"network access is forbidden during offline reproduction: {address!r}")

    def blocked_create_connection(address, *args, **kwargs):  # noqa: ARG001
        attempts.append(repr(address))
        raise RuntimeError(f"network access is forbidden during offline reproduction: {address!r}")

    socket.socket.connect = blocked_connect
    socket.create_connection = blocked_create_connection


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    output_root = Path(args.output_root).resolve()
    if output_root.exists() and any(output_root.iterdir()):
        raise RuntimeError(f"reproduction output must be empty: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)

    os.environ.pop("TUSHARE_TOKEN", None)
    network_attempts: list[str] = []
    install_offline_guard(network_attempts)

    comparisons = {}
    for split, expected_id in EXPERIMENT_IDS.items():
        result = run_phase4a_experiment(
            root / CONFIG,
            split,
            project_root=root,
            output_root=output_root,
        )
        if result.experiment_id != expected_id:
            raise RuntimeError(
                f"{split} experiment id changed: {result.experiment_id} != {expected_id}"
            )
        frozen = root / FROZEN_OUTPUT_ROOT / expected_id
        if not (frozen / "_SUCCESS").is_file():
            raise RuntimeError(f"frozen {split} output is missing: {frozen}")
        frozen_hash = directory_hash(frozen)
        reproduced_hash = directory_hash(result.output_dir)
        if frozen_hash != reproduced_hash:
            raise RuntimeError(
                f"{split} output hash mismatch: {reproduced_hash} != {frozen_hash}"
            )
        comparisons[split] = {
            "experiment_id": expected_id,
            "frozen_hash": frozen_hash,
            "reproduced_hash": reproduced_hash,
            "match": True,
        }

    payload = {
        "status": "PASSED",
        "source": "LOCAL_RAW_REBUILD_INPUTS",
        "network_attempts": len(network_attempts),
        "comparisons": comparisons,
        "output_root": str(output_root),
    }
    (output_root / "reproduction_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
