from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.data.providers.base import MarketDataRequest, SourceBarsResponse
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json


@dataclass(frozen=True)
class RawSnapshot:
    snapshot_id: str
    symbol: str
    adjustment: str
    directory: Path
    response_path: Path
    frame: pd.DataFrame
    metadata: dict[str, Any]
    cache_hit: bool


class RawSnapshotWriter:
    """Atomically publish and verify immutable source-native snapshots."""
    def __init__(self, raw_root: str | Path, tmp_root: str | Path) -> None:
        self.raw_root = Path(raw_root)
        self.tmp_root = Path(tmp_root)

    def write(
        self,
        response: SourceBarsResponse,
        request: MarketDataRequest,
        provider_name: str,
        provider_version: str,
    ) -> RawSnapshot:
        """Write one source response without business normalization."""
        csv_bytes = response.frame.to_csv(index=False, lineterminator="\n").encode("utf-8-sig")
        request_payload = {
            "provider": provider_name,
            "provider_version": provider_version,
            "request": request.to_dict(),
            "symbol": response.symbol,
            "adjustment": response.adjustment,
            "serialization": "csv_utf8_sig",
        }
        snapshot_id = sha256_bytes(csv_bytes + canonical_json(request_payload))[:16]
        target = (
            self.raw_root
            / f"symbol={response.symbol}"
            / f"adjust={response.adjustment}"
            / f"snapshot={snapshot_id}"
        )
        if target.exists():
            return self.load(target, expected_snapshot_id=snapshot_id, cache_hit=True)

        metadata = {
            **request_payload,
            "snapshot_id": snapshot_id,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "attempts": response.attempts,
            "rows": int(len(response.frame)),
            "columns": [str(column) for column in response.frame.columns],
            "source_dtypes": {str(column): str(dtype) for column, dtype in response.frame.dtypes.items()},
            "serialization_note": (
                "Column names and values are not business-normalized. CSV reload may infer different pandas dtypes."
            ),
            "response_sha256": sha256_bytes(csv_bytes),
        }
        with atomic_directory(target, self.tmp_root) as temporary:
            response_path = temporary / "response.csv"
            response_path.write_bytes(csv_bytes)
            write_json(temporary / "request.json", request.to_dict())
            write_json(temporary / "source_metadata.json", metadata)
            write_json(
                temporary / "checksum.json",
                {"response.csv": {"sha256": metadata["response_sha256"], "size_bytes": len(csv_bytes)}},
            )
        return self.load(target, expected_snapshot_id=snapshot_id, cache_hit=False)

    def find(
        self,
        request: MarketDataRequest,
        provider_name: str,
        provider_version: str,
        symbol: str,
        adjustment: str,
    ) -> RawSnapshot | None:
        """Find the newest complete raw snapshot matching an exact source request."""

        candidates: list[tuple[str, Path]] = []
        parent = self.raw_root / f"symbol={symbol}" / f"adjust={adjustment}"
        for directory in parent.glob("snapshot=*"):
            metadata_path = directory / "source_metadata.json"
            if not (directory / "_SUCCESS").exists() or not metadata_path.exists():
                continue
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if (
                metadata.get("provider") == provider_name
                and metadata.get("provider_version") == provider_version
                and canonical_json(metadata.get("request")) == canonical_json(request.to_dict())
                and metadata.get("symbol") == symbol
                and metadata.get("adjustment") == adjustment
            ):
                candidates.append((str(metadata.get("created_at_utc", "")), directory))
        if not candidates:
            return None
        return self.load(max(candidates)[1], cache_hit=True)

    @staticmethod
    def load(
        directory: str | Path, *, expected_snapshot_id: str | None = None, cache_hit: bool = True
    ) -> RawSnapshot:
        """Load a complete raw snapshot and verify its content hash."""
        directory = Path(directory)
        required = [
            directory / "_SUCCESS",
            directory / "response.csv",
            directory / "request.json",
            directory / "source_metadata.json",
            directory / "checksum.json",
        ]
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise FileNotFoundError(f"raw snapshot is incomplete: {missing}")
        metadata = json.loads((directory / "source_metadata.json").read_text(encoding="utf-8"))
        snapshot_id = str(metadata["snapshot_id"])
        if expected_snapshot_id is not None and snapshot_id != expected_snapshot_id:
            raise ValueError(f"raw snapshot id mismatch: expected={expected_snapshot_id}, actual={snapshot_id}")
        actual_hash = sha256_file(directory / "response.csv")
        if actual_hash != metadata["response_sha256"]:
            raise ValueError(f"raw snapshot checksum mismatch: {directory}")
        frame = pd.read_csv(directory / "response.csv", encoding="utf-8-sig")
        if frame.columns.tolist() != metadata["columns"]:
            raise ValueError(f"raw snapshot columns changed: {directory}")
        return RawSnapshot(
            snapshot_id=snapshot_id,
            symbol=str(metadata["symbol"]),
            adjustment=str(metadata["adjustment"]),
            directory=directory,
            response_path=directory / "response.csv",
            frame=frame,
            metadata=metadata,
            cache_hit=cache_hit,
        )
