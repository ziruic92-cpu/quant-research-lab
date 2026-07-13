from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from quant_lab.data.calendar import AkShareChinaTradingCalendar, TradingCalendar
from quant_lab.data.config import ETFDataConfig
from quant_lab.data.manifest import ManifestBuilder
from quant_lab.data.normalization import ETFBarNormalizer
from quant_lab.data.providers import AkShareEtfProvider, MarketDataProvider
from quant_lab.data.quality_v2 import DataQualityError, build_processed_quality_report
from quant_lab.data.raw import RawSnapshot, RawSnapshotWriter
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProcessedDataset:
    dataset_id: str
    directory: Path
    panel_path: Path
    manifest_path: Path
    quality_path: Path
    lineage_path: Path
    panel: pd.DataFrame
    manifest: dict[str, Any]
    quality: dict[str, Any]
    cache_hit: bool
    run_report_path: Path


class ETFDataPipeline:
    """Orchestrate source fetch, raw storage, normalization, gating, and publication."""
    def __init__(
        self,
        config: ETFDataConfig,
        *,
        project_root: str | Path = ".",
        provider: MarketDataProvider | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        self.config = config
        self.project_root = Path(project_root).resolve()
        retry = config.retry
        self.provider = provider or AkShareEtfProvider(
            max_attempts=retry.max_attempts,
            initial_backoff=retry.initial_backoff,
            backoff_multiplier=retry.backoff_multiplier,
            max_backoff=retry.max_backoff,
        )
        if calendar is not None:
            self.calendar = calendar
        elif config.calendar.provider == "akshare_sina":
            self.calendar = AkShareChinaTradingCalendar(client=getattr(self.provider, "client", None))
        else:
            raise ValueError(f"unsupported calendar provider without injection: {config.calendar.provider}")
        self.raw_root = self._resolve(config.paths.raw_root)
        self.processed_root = self._resolve(config.paths.processed_root)
        self.run_root = self._resolve(config.paths.run_root)
        self.tmp_root = self._resolve(config.paths.tmp_root)

    def run(self, *, refresh: bool = False) -> ProcessedDataset:
        """Build or load one audited processed ETF dataset."""
        request = self.config.request  # Re-validates before any network call.
        request_id = sha256_bytes(
            canonical_json({"provider": self.provider.name, "config": self.config.to_dict()})
        )[:16]
        run_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex[:8]}"
        run_directory = self.run_root / f"run={run_id}"
        run_directory.mkdir(parents=True, exist_ok=False)
        run_report_path = run_directory / "quality_report.json"
        stages: list[dict[str, Any]] = []
        raw_snapshots: list[RawSnapshot] = []
        fetch_status: list[dict[str, Any]] = []
        current_stage = "configuration"
        current_symbol: str | None = None
        current_adjustment: str | None = None

        try:
            stages.append(_stage("configuration", "PASS"))
            latest_path = self.processed_root / f"request={request_id}" / "latest.json"
            if not refresh and latest_path.exists():
                latest = json.loads(latest_path.read_text(encoding="utf-8"))
                dataset = self._load_dataset(
                    latest_path.parent / f"dataset={latest['dataset_id']}", cache_hit=True, run_report_path=run_report_path
                )
                stages.append(_stage("processed_cache", "PASS", cache_hit=True))
                cached_report = dict(dataset.quality)
                cached_report["run_id"] = run_id
                cached_report["cache_hit"] = True
                cached_report["stages"] = stages
                write_json(run_report_path, cached_report)
                write_json(run_directory / "run_status.json", {"status": cached_report["status"], "dataset_id": dataset.dataset_id})
                return ProcessedDataset(**{**dataset.__dict__, "run_report_path": run_report_path})

            current_stage = "source_fetch_and_raw_snapshot"
            writer = RawSnapshotWriter(self.raw_root, self.tmp_root)
            adjustments = ("none",) if self.config.adjust == "none" else ("none", self.config.adjust)
            for symbol in request.symbols:
                current_symbol = symbol
                for adjustment in adjustments:
                    current_adjustment = adjustment
                    snapshot = None if refresh else writer.find(
                        request, self.provider.name, self.provider.version, symbol, adjustment
                    )
                    if snapshot is None:
                        response = self.provider.fetch_source_bars(request, symbol, adjustment)
                        snapshot = writer.write(response, request, self.provider.name, self.provider.version)
                        attempts = response.attempts
                        rows = len(response.frame)
                    else:
                        attempts = 0
                        rows = len(snapshot.frame)
                    raw_snapshots.append(snapshot)
                    fetch_status.append(
                        {
                            "symbol": symbol,
                            "adjustment": adjustment,
                            "status": "PASS",
                            "attempts": attempts,
                            "rows": rows,
                            "raw_snapshot_id": snapshot.snapshot_id,
                            "cache_hit": snapshot.cache_hit,
                        }
                    )
            stages.append(
                _stage(
                    current_stage,
                    "PASS",
                    raw_snapshot_ids=[snapshot.snapshot_id for snapshot in raw_snapshots],
                    symbol_adjustment_status=fetch_status,
                )
            )

            current_stage = "normalization"
            normalizer = ETFBarNormalizer()
            normalized = normalizer.normalize(
                raw_snapshots,
                adjustment=self.config.adjust,
                schema_version=self.config.schema_version,
            )
            panel_bytes = normalized.panel.to_csv(index=False, lineterminator="\n").encode("utf-8")
            dataset_id = sha256_bytes(
                panel_bytes
                + canonical_json(
                    {
                        "request_id": request_id,
                        "lineage": normalized.lineage_rows,
                        "schema_version": self.config.schema_version,
                    }
                )
            )[:16]
            stages.append(_stage(current_stage, "PASS", rows=len(normalized.panel)))

            current_stage = "trading_calendar"
            calendar_error = None
            calendar_dates = None
            try:
                calendar_dates = self.calendar.dates(request.start_date, request.end_date)
                if len(calendar_dates) == 0:
                    raise ValueError("trading calendar returned no dates for the requested range")
                stages.append(_stage(current_stage, "PASS", dates=len(calendar_dates)))
            except Exception as exc:
                calendar_error = str(exc)
                stages.append(_stage(current_stage, "FAILED" if self.config.calendar.strict else "WARNING", error=str(exc)))

            current_stage = "quality_gate"
            quality = build_processed_quality_report(
                normalized.panel,
                request,
                dataset_id=dataset_id,
                schema_version=self.config.schema_version,
                calendar_dates=calendar_dates,
                calendar_name=self.calendar.name,
                calendar_error=calendar_error,
                calendar_strict=self.config.calendar.strict,
                missing_trading_dates_are_errors=self.config.quality.missing_trading_dates_are_errors,
                zero_volume_is_warning=self.config.quality.zero_volume_is_warning,
                stages=stages,
                inherited_warnings=normalized.warnings,
            )
            if quality["status"] == "FAILED":
                raise DataQualityError(quality)
            stages.append(_stage(current_stage, quality["status"]))
            quality["stages"] = stages

            current_stage = "processed_publish"
            target = self.processed_root / f"request={request_id}" / f"dataset={dataset_id}"
            if target.exists():
                dataset = self._load_dataset(target, cache_hit=True, run_report_path=run_report_path)
            else:
                with atomic_directory(target, self.tmp_root) as temporary:
                    panel_path = temporary / "price_panel.csv"
                    panel_path.write_bytes(panel_bytes)
                    quality_path = temporary / "quality_report.json"
                    write_json(quality_path, quality)
                    lineage_path = temporary / "lineage.json"
                    write_json(
                        lineage_path,
                        {
                            "dataset_id": dataset_id,
                            "normalizer_version": normalizer.version,
                            "schema_version": self.config.schema_version,
                            "rows": normalized.lineage_rows,
                        },
                    )
                    manifest = ManifestBuilder(self.project_root).build(
                        dataset_id=dataset_id,
                        provider_name=self.provider.name,
                        provider_version=self.provider.version,
                        request=request.to_dict(),
                        resolved_config=self.config.to_dict(),
                        raw_snapshot_ids=[snapshot.snapshot_id for snapshot in raw_snapshots],
                        adjustment=self.config.adjust,
                        schema_version=self.config.schema_version,
                        normalizer_version=normalizer.version,
                        signal_price_policy=self.config.signal_price_basis,
                        execution_price_policy=self.config.execution_price_basis,
                        corporate_action_policy=self.config.corporate_action_policy,
                        returned_symbols=sorted(normalized.panel["symbol"].unique().tolist()),
                        warnings=quality["warnings"],
                        files=[panel_path, quality_path, lineage_path],
                        base_directory=temporary,
                    )
                    write_json(temporary / "manifest.json", manifest)
                dataset = self._load_dataset(target, cache_hit=False, run_report_path=run_report_path)
            stages.append(_stage(current_stage, "PASS"))
            quality = dict(dataset.quality)
            quality["run_id"] = run_id
            quality["cache_hit"] = dataset.cache_hit
            quality["stages"] = stages
            write_json(run_report_path, quality)
            write_json(run_directory / "run_status.json", {"status": quality["status"], "dataset_id": dataset_id})
            write_json(latest_path, {"dataset_id": dataset_id})
            return ProcessedDataset(**{**dataset.__dict__, "run_report_path": run_report_path})
        except Exception as exc:
            if current_stage == "source_fetch_and_raw_snapshot" and current_symbol is not None:
                failed_key = (current_symbol, current_adjustment)
                recorded_keys = {(item["symbol"], item["adjustment"]) for item in fetch_status}
                if failed_key not in recorded_keys:
                    fetch_status.append(
                        {
                            "symbol": current_symbol,
                            "adjustment": current_adjustment,
                            "status": "FAILED",
                            "attempts": None,
                            "rows": 0,
                            "raw_snapshot_id": None,
                            "error": str(exc),
                        }
                    )
            if isinstance(exc, DataQualityError):
                failure = dict(exc.report)
            else:
                failure = {
                    "dataset_id": None,
                    "schema_version": self.config.schema_version,
                    "request": request.to_dict(),
                    "symbols": list(request.symbols),
                    "warnings": [],
                    "errors": [str(exc)],
                }
            failure.update(
                {
                    "run_id": run_id,
                    "status": "FAILED",
                    "failed_stage": current_stage,
                    "exception_type": type(exc).__name__,
                    "error_message": str(exc),
                    "symbol": current_symbol,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "available_raw_snapshot_ids": [snapshot.snapshot_id for snapshot in raw_snapshots],
                    "source_fetch_status": fetch_status,
                    "symbol_status": failure.get("symbol_status") or _failed_symbol_status(
                        request.symbols, fetch_status, str(exc)
                    ),
                    "stages": stages + [_stage(current_stage, "FAILED", error=str(exc))],
                }
            )
            write_json(run_report_path, failure)
            write_json(run_directory / "run_status.json", {"status": "FAILED", "failed_stage": current_stage})
            LOGGER.exception("ETF data pipeline failed at stage=%s symbol=%s", current_stage, current_symbol)
            raise

    def _load_dataset(self, directory: Path, *, cache_hit: bool, run_report_path: Path) -> ProcessedDataset:
        required = [
            directory / "_SUCCESS",
            directory / "price_panel.csv",
            directory / "manifest.json",
            directory / "quality_report.json",
            directory / "lineage.json",
        ]
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise FileNotFoundError(f"processed dataset is incomplete: {missing}")
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        for record in manifest.get("files", []):
            path = directory / record["path"]
            if sha256_file(path) != record["sha256"]:
                raise ValueError(f"processed dataset checksum mismatch: {path}")
        panel = pd.read_csv(directory / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
        quality = json.loads((directory / "quality_report.json").read_text(encoding="utf-8"))
        return ProcessedDataset(
            dataset_id=str(manifest["dataset_id"]),
            directory=directory,
            panel_path=directory / "price_panel.csv",
            manifest_path=directory / "manifest.json",
            quality_path=directory / "quality_report.json",
            lineage_path=directory / "lineage.json",
            panel=panel,
            manifest=manifest,
            quality=quality,
            cache_hit=cache_hit,
            run_report_path=run_report_path,
        )

    def _resolve(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else self.project_root / path


def _stage(name: str, status: str, **details: Any) -> dict[str, Any]:
    return {
        "stage": name,
        "status": status,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        **details,
    }


def _failed_symbol_status(
    symbols: tuple[str, ...], fetch_status: list[dict[str, Any]], error: str
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for symbol in symbols:
        entries = [item for item in fetch_status if item["symbol"] == symbol]
        failed = [item for item in entries if item["status"] == "FAILED"]
        result[symbol] = {
            "status": "FAILED" if failed else "NOT_RUN",
            "requested_range": None,
            "actual_range": None,
            "row_count": int(sum(item.get("rows", 0) or 0 for item in entries)),
            "missing_trading_dates": [],
            "duplicate_count": None,
            "null_count": None,
            "error": failed[0].get("error", error) if failed else "not reached because an earlier source request failed",
        }
    return result
