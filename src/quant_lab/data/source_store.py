from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.data.providers.base import MarketDataRequest
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json


@dataclass(frozen=True)
class SourceSnapshot:
    snapshot_id: str
    provider: str
    interface: str
    symbol: str
    directory: Path
    frame: pd.DataFrame
    metadata: dict[str, Any]
    cache_hit: bool


class SourceSnapshotStore:
    """Generic immutable store for provider-native interface responses."""

    def __init__(self, root: str | Path, tmp_root: str | Path) -> None:
        self.root, self.tmp_root = Path(root), Path(tmp_root)

    def write(self, response: Any, request: MarketDataRequest, provider: str, version: str) -> SourceSnapshot:
        request_key = self._request_key(provider, response.interface, response.provider_symbol, request)
        csv_bytes = response.frame.to_csv(index=False, lineterminator="\n").encode("utf-8")
        segments = list(getattr(response, "segments", ()) or ())
        identity = request_key if not segments else {**request_key, "request_segments": segments}
        snapshot_id = sha256_bytes(csv_bytes + canonical_json(identity))[:16]
        target = self._parent(provider, response.interface, response.provider_symbol) / f"snapshot={snapshot_id}"
        if target.exists():
            return self.load(target, True)
        metadata = {**request_key, "snapshot_id": snapshot_id, "provider_version": version,
                    "created_at_utc": datetime.now(timezone.utc).isoformat(), "attempts": int(response.attempts),
                    "rows": len(response.frame), "columns": response.frame.columns.tolist(),
                    "dtypes": {c: str(t) for c, t in response.frame.dtypes.items()},
                    "response_sha256": sha256_bytes(csv_bytes), "serialization": "csv_utf8",
                    "request_segments": segments, "chunked_request": bool(segments)}
        with atomic_directory(target, self.tmp_root) as temp:
            (temp / "response.csv").write_bytes(csv_bytes)
            write_json(temp / "request.json", request_key)
            write_json(temp / "source_metadata.json", metadata)
            write_json(temp / "checksum.json", {"response.csv": metadata["response_sha256"]})
        return self.load(target, False)

    def find(self, provider: str, interface: str, provider_symbol: str,
             request: MarketDataRequest) -> SourceSnapshot | None:
        expected = self._request_key(provider, interface, provider_symbol, request)
        found = []
        for directory in self._parent(provider, interface, provider_symbol).glob("snapshot=*"):
            meta = directory / "source_metadata.json"
            if not (directory / "_SUCCESS").exists() or not meta.exists():
                continue
            value = json.loads(meta.read_text(encoding="utf-8"))
            if all(value.get(k) == v for k, v in expected.items()):
                found.append((value.get("created_at_utc", ""), directory))
        return self.load(max(found)[1], True) if found else None

    @staticmethod
    def load(directory: str | Path, cache_hit: bool = True) -> SourceSnapshot:
        directory = Path(directory)
        metadata = json.loads((directory / "source_metadata.json").read_text(encoding="utf-8"))
        path = directory / "response.csv"
        if not (directory / "_SUCCESS").exists() or sha256_file(path) != metadata["response_sha256"]:
            raise ValueError(f"invalid source snapshot: {directory}")
        frame = pd.read_csv(path, dtype={"ts_code": str, "trade_date": str, "cal_date": str})
        if frame.columns.tolist() != metadata["columns"]:
            raise ValueError(f"source snapshot columns changed: {directory}")
        return SourceSnapshot(metadata["snapshot_id"], metadata["provider"], metadata["interface"],
                              metadata["provider_symbol"], directory, frame, metadata, cache_hit)

    def _parent(self, provider: str, interface: str, symbol: str) -> Path:
        return self.root / provider / interface / f"symbol={symbol}"

    @staticmethod
    def _request_key(provider: str, interface: str, symbol: str, request: MarketDataRequest) -> dict[str, Any]:
        return {"provider": provider, "interface": interface, "provider_symbol": symbol,
                "start_date": request.start_date, "end_date": request.end_date,
                "frequency": request.frequency, "asset_type": request.asset_type,
                "market": request.market, "request_version": "1"}
