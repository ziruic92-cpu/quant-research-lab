from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.data.loaders import load_price_panel_csv
from quant_lab.data.providers.base import MarketDataProvider, MarketDataRequest
from quant_lab.data.quality import make_price_panel_quality_report
from quant_lab.data.validation import validate_price_panel


@dataclass(frozen=True)
class DataSnapshot:
    snapshot_id: str
    directory: Path
    panel_path: Path
    manifest_path: Path
    quality_path: Path
    panel: pd.DataFrame
    manifest: dict[str, Any]
    quality: dict[str, Any]
    cache_hit: bool


def request_fingerprint(provider_name: str, request: MarketDataRequest) -> str:
    payload = {"provider": provider_name, "request": request.to_dict(), "schema_version": 1}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def fetch_price_snapshot(
    provider: MarketDataProvider,
    request: MarketDataRequest,
    raw_root: str | Path = "data/legacy/market_bars",
    refresh: bool = False,
) -> DataSnapshot:
    """Legacy standardized-panel cache retained for teaching compatibility.

    This is not the Phase 1B source-native raw layer. New ETF datasets must use
    ETFDataPipeline, which separates raw responses from processed panels.
    """

    request_id = request_fingerprint(provider.name, request)
    request_directory = Path(raw_root) / provider.name / request_id
    latest_path = request_directory / "latest.json"

    if not refresh and not latest_path.exists():
        _migrate_legacy_snapshot(request_directory, request_id)
    if not refresh and latest_path.exists():
        latest = _read_json(latest_path)
        return _load_cached_snapshot(request_directory, str(latest["snapshot_id"]), cache_hit=True)

    panel = provider.fetch_bars(request)
    validate_price_panel(panel)
    panel = panel.sort_values(["date", "symbol"]).reset_index(drop=True)
    quality = make_price_panel_quality_report(panel)

    csv_bytes = panel.to_csv(index=False).encode("utf-8")
    panel_hash = hashlib.sha256(csv_bytes).hexdigest()
    snapshot_id = panel_hash[:16]
    directory = request_directory / snapshot_id
    panel_path = directory / "price_panel.csv"
    manifest_path = directory / "manifest.json"
    quality_path = directory / "quality.json"
    if directory.exists():
        _write_json(latest_path, {"snapshot_id": snapshot_id})
        return _load_cached_snapshot(request_directory, snapshot_id, cache_hit=False)

    directory.mkdir(parents=True, exist_ok=False)
    panel_path.write_bytes(csv_bytes)
    manifest = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "request_id": request_id,
        "provider": provider.name,
        "provider_version": provider.version,
        "request": request.to_dict(),
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "panel_file": panel_path.name,
        "panel_sha256": panel_hash,
        "rows": quality["rows"],
        "symbols": quality["symbols"],
        "date_min": quality["date_min"],
        "date_max": quality["date_max"],
    }
    _write_json(manifest_path, manifest)
    _write_json(quality_path, quality)
    _write_json(latest_path, {"snapshot_id": snapshot_id})
    return DataSnapshot(
        snapshot_id=snapshot_id,
        directory=directory,
        panel_path=panel_path,
        manifest_path=manifest_path,
        quality_path=quality_path,
        panel=panel,
        manifest=manifest,
        quality=quality,
        cache_hit=False,
    )


def _load_cached_snapshot(request_directory: Path, snapshot_id: str, cache_hit: bool) -> DataSnapshot:
    directory = request_directory / snapshot_id
    panel_path = directory / "price_panel.csv"
    manifest_path = directory / "manifest.json"
    quality_path = directory / "quality.json"
    missing = [path for path in [panel_path, manifest_path, quality_path] if not path.exists()]
    if missing:
        raise FileNotFoundError(f"cached snapshot is incomplete: {missing}")

    manifest = _read_json(manifest_path)
    expected_hash = manifest.get("panel_sha256")
    actual_hash = _sha256_file(panel_path)
    if expected_hash != actual_hash:
        raise ValueError(f"cached snapshot hash mismatch: {panel_path}")
    panel = load_price_panel_csv(panel_path)
    quality = _read_json(quality_path)
    return DataSnapshot(
        snapshot_id=snapshot_id,
        directory=directory,
        panel_path=panel_path,
        manifest_path=manifest_path,
        quality_path=quality_path,
        panel=panel,
        manifest=manifest,
        quality=quality,
        cache_hit=cache_hit,
    )


def _migrate_legacy_snapshot(request_directory: Path, request_id: str) -> None:
    """Convert the first request-keyed cache layout to content-addressed storage."""

    legacy_panel = request_directory / "price_panel.csv"
    legacy_manifest = request_directory / "manifest.json"
    legacy_quality = request_directory / "quality.json"
    if not all(path.exists() for path in [legacy_panel, legacy_manifest, legacy_quality]):
        return

    panel_hash = _sha256_file(legacy_panel)
    snapshot_id = panel_hash[:16]
    directory = request_directory / snapshot_id
    directory.mkdir(parents=True, exist_ok=True)
    panel_path = directory / "price_panel.csv"
    manifest_path = directory / "manifest.json"
    quality_path = directory / "quality.json"
    if not panel_path.exists():
        panel_path.write_bytes(legacy_panel.read_bytes())
    manifest = _read_json(legacy_manifest)
    manifest.update(
        {
            "schema_version": 1,
            "request_id": request_id,
            "snapshot_id": snapshot_id,
            "panel_file": panel_path.name,
            "panel_sha256": panel_hash,
        }
    )
    _write_json(manifest_path, manifest)
    _write_json(quality_path, _read_json(legacy_quality))
    _write_json(request_directory / "latest.json", {"snapshot_id": snapshot_id})


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write("\n")
