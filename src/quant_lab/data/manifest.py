from __future__ import annotations

import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant_lab.data.reliability import git_state, sha256_file


class ManifestBuilder:
    """Build environment, Git, lineage, policy, and file-hash metadata."""
    def __init__(self, repo_root: str | Path) -> None:
        self.repo_root = Path(repo_root)

    def build(
        self,
        *,
        dataset_id: str,
        provider_name: str,
        provider_version: str,
        request: dict[str, Any],
        resolved_config: dict[str, Any],
        raw_snapshot_ids: list[str],
        adjustment: str,
        schema_version: str,
        normalizer_version: str,
        signal_price_policy: str,
        execution_price_policy: str,
        corporate_action_policy: str,
        returned_symbols: list[str],
        warnings: list[str],
        files: list[Path],
        base_directory: Path,
    ) -> dict[str, Any]:
        try:
            import akshare as ak

            akshare_version = str(getattr(ak, "__version__", "unknown"))
        except ImportError:
            akshare_version = None
        file_records = [
            {
                "path": path.relative_to(base_directory).as_posix(),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
            for path in files
        ]
        return {
            "dataset_id": dataset_id,
            "dataset_type": "etf_daily_bars",
            "asset_type": "ETF",
            "source": "AKShare",
            "provider_name": provider_name,
            "provider_version": provider_version,
            "request": request,
            "resolved_config": resolved_config,
            "symbols": returned_symbols,
            "requested_symbols": list(request["symbols"]),
            "returned_symbols": returned_symbols,
            "raw_snapshot_ids": raw_snapshot_ids,
            "adjust_type": adjustment,
            "signal_price_policy": signal_price_policy,
            "execution_price_policy": execution_price_policy,
            "corporate_action_policy": corporate_action_policy,
            "schema_version": schema_version,
            "normalizer_version": normalizer_version,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "python_version": sys.version.split()[0],
            "pandas_version": pd.__version__,
            "numpy_version": np.__version__,
            "akshare_version": akshare_version,
            "platform": platform.platform(),
            **git_state(self.repo_root),
            "warnings": warnings,
            "files": file_records,
        }
