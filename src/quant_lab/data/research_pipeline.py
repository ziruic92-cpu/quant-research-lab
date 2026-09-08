from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd
import numpy as np

from quant_lab.data.providers import MarketDataRequest
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.reliability import atomic_directory, canonical_json, git_state, sha256_bytes, sha256_file, write_json
from quant_lab.data.research_config import ResearchDataConfig
from quant_lab.data.source_store import SourceSnapshot, SourceSnapshotStore
from quant_lab.data.symbols import SymbolMapper
from quant_lab.data.tushare_normalization import (
    TUSHARE_PROCESSED_COLUMNS,
    ResearchDateAlignmentError,
    TushareETFNormalizer,
)


@dataclass(frozen=True)
class ResearchDataset:
    dataset_id: str
    content_hash: str
    directory: Path
    panel: pd.DataFrame
    quality: dict[str, Any]
    manifest: dict[str, Any]
    run_report_path: Path
    cache_type: str


class ResearchDataPipeline:
    """Independent long-history ETF dataset pipeline with dynamic listing coverage."""

    def __init__(
        self,
        config: ResearchDataConfig,
        *,
        project_root: str | Path = ".",
        provider: TushareETFProvider | None = None,
        processed_root_override: str | Path | None = None,
        run_root_override: str | Path | None = None,
        tmp_root_override: str | Path | None = None,
    ) -> None:
        self.config = config
        self.root = Path(project_root).resolve()
        self.processed_root = self._path(processed_root_override or config.processed_root)
        self.run_root = self._path(run_root_override or config.run_root)
        self.tmp_root = self._path(tmp_root_override or config.tmp_root)
        self.provider = provider or TushareETFProvider(token_env_var=config.token_env_var)
        self.store = SourceSnapshotStore(self._path(config.raw_root), self.tmp_root)

    def run(self, *, refresh: bool = False, offline: bool = False, force_rebuild: bool = False) -> ResearchDataset:
        request = MarketDataRequest(self.config.symbols, self.config.start_date, self.config.end_date)
        request_id = sha256_bytes(canonical_json(self.config.resolved_payload))[:16]
        latest = self.processed_root / f"request={request_id}" / "latest.json"
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
        run_dir = self.run_root / f"run={run_id}"
        run_dir.mkdir(parents=True, exist_ok=False)
        report_path = run_dir / "quality_report.json"
        try:
            if latest.exists() and not refresh and not force_rebuild and not offline:
                dataset_id = json.loads(latest.read_text(encoding="utf-8"))["dataset_id"]
                cached = self._load(latest.parent / f"dataset={dataset_id}", report_path, "PROCESSED_CACHE")
                write_json(report_path, {"status": "PASS", "data_gate": "PASSED", "cache_type": "PROCESSED_CACHE",
                    "dataset_id": cached.dataset_id, "content_hash": cached.content_hash, "network_attempts": 0})
                return cached
            snapshots, request_status = self._sources(request, refresh, offline)
            panels, anchors, alignment_audits = [], {}, {}
            for symbol in request.symbols:
                provider_symbol = SymbolMapper.to_tushare(symbol)
                result = TushareETFNormalizer().normalize_symbol_research(
                    snapshots[("fund_daily", provider_symbol)],
                    snapshots[("fund_adj", provider_symbol)],
                    self.config.schema_version,
                    verified_orphan_dates=set(self.config.verified_orphan_dates),
                    allow_controlled_factor_fill=self.config.allow_controlled_factor_fill,
                )
                panels.append(result.panel)
                anchors[symbol] = {"date": result.anchor_date, "factor": result.anchor_factor}
                alignment_audits[symbol] = result.alignment_audit
            accepted_orphans = sorted(
                f"{audit['symbol']}:{record['date']}"
                for audit in alignment_audits.values()
                for record in audit["verified_orphan_adjustments"]
            )
            if accepted_orphans != sorted(self.config.verified_orphan_dates):
                raise ValueError(
                    "configured and observed verified orphan sets differ: "
                    f"configured={sorted(self.config.verified_orphan_dates)}, observed={accepted_orphans}"
                )
            panel = pd.concat(panels, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)
            calendar = snapshots[("trade_cal", "SSE")].frame
            explained_missing = {
                symbol: {record["date"] for record in audit["verified_orphan_adjustments"]}
                for symbol, audit in alignment_audits.items()
            }
            quality, universe_frame = research_quality(panel, calendar, self.config, explained_missing)
            quality["date_alignment"] = alignment_audits
            quality["accepted_verified_orphans"] = accepted_orphans
            quality["evidence_validation"] = self.config.evidence_validation
            if quality["status"] != "PASS":
                raise ValueError(f"research data quality failed: {quality['errors']}")

            panel_bytes = panel.to_csv(index=False, lineterminator="\n", float_format="%.12g").encode("utf-8")
            deterministic = {
                "schema_version": self.config.schema_version,
                "normalizer": TushareETFNormalizer.version,
                "formula": TushareETFNormalizer.formula_version,
                "anchors": anchors,
                "universe": [member.__dict__ for member in self.config.members],
                "date_alignment": alignment_audits,
                "accepted_verified_orphans": accepted_orphans,
                "config_sha256": self.config.config_sha256,
                "evidence_manifest_sha256": self.config.evidence_manifest_sha256,
                "source_snapshot_ids": sorted(snapshot.snapshot_id for snapshot in snapshots.values()),
            }
            content_hash = sha256_bytes(panel_bytes + canonical_json(deterministic))
            dataset_id = content_hash[:16]
            target = latest.parent / f"dataset={dataset_id}"
            if not target.exists():
                with atomic_directory(target, self.tmp_root) as temp:
                    (temp / "price_panel.csv").write_bytes(panel_bytes)
                    universe_frame.to_csv(temp / "universe.csv", index=False, lineterminator="\n")
                    write_json(temp / "quality_report.json", quality)
                    lineage = {
                        "source_snapshots": [
                            {"provider": snapshot.provider, "interface": snapshot.interface,
                             "symbol": snapshot.symbol, "snapshot_id": snapshot.snapshot_id}
                            for snapshot in snapshots.values()
                        ],
                        "date_alignment": alignment_audits,
                        "accepted_verified_orphans": accepted_orphans,
                        "evidence_validation": self.config.evidence_validation,
                        "config_sha256": self.config.config_sha256,
                        "evidence_manifest_sha256": self.config.evidence_manifest_sha256,
                    }
                    write_json(temp / "lineage.json", lineage)
                    files = [temp / name for name in ("price_panel.csv", "universe.csv", "quality_report.json", "lineage.json")]
                    manifest = {
                        "dataset_name": self.config.name,
                        "dataset_id": dataset_id,
                        "content_hash": content_hash,
                        "primary_provider": "Tushare",
                        "role": "research_dataset",
                        "resolved_config": self.config.resolved_payload,
                        "credential_source": "environment",
                        "credential_value_stored": False,
                        "field_units": {"prices": "CNY", "volume": "share", "amount": "CNY"},
                        "survivorship_bias_eliminated": False,
                        "git": git_state(self.root),
                        **deterministic,
                        "files": [{"path": file.name, "sha256": sha256_file(file), "size_bytes": file.stat().st_size} for file in files],
                    }
                    write_json(temp / "manifest.json", manifest)
            write_json(latest, {"dataset_id": dataset_id, "content_hash": content_hash})
            dataset = self._load(target, report_path, "RAW_REBUILD" if offline else "ONLINE_BUILD")
            run_report = {
                "status": "PASS", "data_gate": "PASSED", "offline_mode": offline,
                "cache_type": dataset.cache_type, "dataset_id": dataset_id, "content_hash": content_hash,
                "rows": len(panel), "symbols": len(request.symbols), "request_status": request_status,
                "network_attempts": sum(int(item["attempts"]) for item in request_status),
                "accepted_verified_orphans": accepted_orphans,
                "config_sha256": self.config.config_sha256,
                "evidence_manifest_sha256": self.config.evidence_manifest_sha256,
            }
            write_json(report_path, run_report)
            return ResearchDataset(**{**dataset.__dict__, "run_report_path": report_path})
        except Exception as exc:
            failure = {
                "status": "FAILED", "data_gate": "NOT_PASSED", "offline_mode": offline,
                "failed_stage": "research_dataset_build", "exception_type": type(exc).__name__, "error": str(exc),
            }
            if isinstance(exc, ResearchDateAlignmentError):
                failure["date_alignment_failure"] = exc.details
            write_json(report_path, failure)
            raise

    def _sources(self, request: MarketDataRequest, refresh: bool, offline: bool):
        snapshots: dict[tuple[str, str], SourceSnapshot] = {}
        statuses = []
        keys = [
            (interface, SymbolMapper.to_tushare(symbol), symbol)
            for symbol in request.symbols for interface in ("fund_daily", "fund_adj")
        ] + [("trade_cal", "SSE", "SSE")]
        for interface, provider_symbol, internal_symbol in keys:
            snapshot = None if refresh else self.store.find("tushare", interface, provider_symbol, request)
            if snapshot is None:
                if offline:
                    raise FileNotFoundError(f"offline research snapshot missing: {interface}/{provider_symbol}")
                response = (
                    self.provider.fetch_calendar(request)
                    if interface == "trade_cal"
                    else self.provider.fetch_source_chunked(
                        request, internal_symbol, interface, chunk_years=self.config.date_chunk_years
                    )
                )
                snapshot = self.store.write(response, request, "tushare", self.provider.version)
                source, attempts = "NETWORK", response.attempts
            else:
                source, attempts = "RAW_SNAPSHOT", 0
            snapshots[(interface, provider_symbol)] = snapshot
            statuses.append({
                "provider": "tushare", "interface": interface, "symbol": provider_symbol,
                "status": "PASS", "source": source, "attempts": attempts,
                "snapshot_id": snapshot.snapshot_id, "rows": len(snapshot.frame),
                "request_segments": snapshot.metadata.get("request_segments", []),
                "limit_warnings": [
                    segment for segment in snapshot.metadata.get("request_segments", [])
                    if segment.get("limit_warning")
                ],
            })
        return snapshots, statuses

    def _load(self, directory: Path, report_path: Path, cache_type: str) -> ResearchDataset:
        from quant_lab.data.reliability import verify_manifest_files
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        verify_manifest_files(directory, manifest)
        for record in manifest["files"]:
            if sha256_file(directory / record["path"]) != record["sha256"]:
                raise ValueError(f"research processed hash mismatch: {record['path']}")
        panel = pd.read_csv(directory / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
        quality = json.loads((directory / "quality_report.json").read_text(encoding="utf-8"))
        return ResearchDataset(
            manifest["dataset_id"], manifest["content_hash"], directory, panel,
            quality, manifest, report_path, cache_type,
        )

    def _path(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else self.root / path


def research_quality(
    panel: pd.DataFrame,
    calendar: pd.DataFrame,
    config: ResearchDataConfig,
    explained_missing_by_symbol: dict[str, set[str]] | None = None,
) -> tuple[dict[str, Any], pd.DataFrame]:
    errors: list[str] = []
    if panel.columns.tolist() != TUSHARE_PROCESSED_COLUMNS:
        errors.append("schema mismatch")
    duplicate_keys = int(panel.duplicated(["date", "symbol"]).sum())
    null_cells = int(panel.isna().sum().sum())
    if duplicate_keys:
        errors.append("duplicate date-symbol")
    if null_cells:
        errors.append("null values")
    price_columns = [f"{prefix}_{field}" for prefix in ("raw", "adj") for field in ("open", "high", "low", "close")]
    numeric_columns = price_columns + ["adj_factor", "normalized_adj_factor", "volume", "amount"]
    if not np.isfinite(panel[numeric_columns].apply(pd.to_numeric).to_numpy()).all():
        errors.append("non-finite numeric values")
    for column in price_columns + ["adj_factor", "normalized_adj_factor"]:
        if (pd.to_numeric(panel[column]) <= 0).any():
            errors.append(f"non-positive {column}")
    if (pd.to_numeric(panel["volume"]) < 0).any() or (pd.to_numeric(panel["amount"]) < 0).any():
        errors.append("negative volume or amount")
    for prefix in ("raw", "adj"):
        open_, high, low, close = (pd.to_numeric(panel[f"{prefix}_{part}"]) for part in ("open", "high", "low", "close"))
        if (high < pd.concat([open_, close], axis=1).max(axis=1)).any():
            errors.append(f"invalid {prefix} high")
        if (low > pd.concat([open_, close], axis=1).min(axis=1)).any():
            errors.append(f"invalid {prefix} low")
        if (high < low).any():
            errors.append(f"invalid {prefix} high-low")

    open_dates = sorted(pd.to_datetime(calendar.loc[pd.to_numeric(calendar["is_open"]) == 1, "cal_date"].astype(str)))
    if not open_dates:
        errors.append("empty trading calendar")
    latest_expected = open_dates[-1] if open_dates else None
    if not set(pd.to_datetime(panel["date"])).issubset(set(open_dates)):
        errors.append("price dates outside open trading calendar")
    if not pd.to_datetime(panel["date"]).between(config.start_date, config.end_date).all():
        errors.append("price dates outside requested range")
    symbols: dict[str, Any] = {}
    universe_rows = []
    member_map = {member.symbol: member for member in config.members}
    explained_missing_by_symbol = explained_missing_by_symbol or {}
    for symbol, group in panel.groupby("symbol", sort=True):
        actual = set(pd.to_datetime(group["date"]))
        first = min(actual)
        member = member_map[str(symbol)]
        verified_list_date = pd.Timestamp(member.list_date) if member.list_date else None
        expected_start = max(pd.Timestamp(config.start_date), verified_list_date) if verified_list_date is not None else first
        effective_coverage_start = max(expected_start, first)
        expected = {date for date in open_dates if date >= expected_start}
        missing = sorted(expected.difference(actual))
        explained = sorted(
            date for date in missing
            if date.date().isoformat() in explained_missing_by_symbol.get(str(symbol), set())
        )
        unexplained = sorted(set(missing).difference(explained))
        symbol_errors = []
        if len(group) < config.minimum_history_days:
            symbol_errors.append("insufficient total history")
        if len(unexplained) > config.allow_internal_missing_trading_days:
            symbol_errors.append("unexplained missing post-listing trading dates")
        if latest_expected is not None and max(actual) != latest_expected:
            symbol_errors.append("stale last available date")
        if symbol_errors:
            errors.extend(f"{symbol}: {message}" for message in symbol_errors)
        status = "FAILED" if symbol_errors else "PASS"
        symbols[str(symbol)] = {
            "status": status, "rows": len(group), "first_available_date": first.date().isoformat(),
            "verified_list_date": member.list_date,
            "coverage_start_date": expected_start.date().isoformat(),
            "effective_coverage_start_date": effective_coverage_start.date().isoformat(),
            "last_available_date": max(actual).date().isoformat(), "expected_dates_since_first": len(expected),
            "missing_trading_dates": [date.date().isoformat() for date in missing],
            "explained_missing_trading_dates": [date.date().isoformat() for date in explained],
            "unexplained_missing_trading_dates": [date.date().isoformat() for date in unexplained],
            "coverage_ratio": len(actual & expected) / max(len(expected), 1),
        }
        universe_rows.append({
            "symbol": symbol, "provider_symbol": SymbolMapper.to_tushare(str(symbol)),
            "exposure": member.exposure, "cross_border": member.cross_border,
            "verified_list_date": member.list_date,
            "effective_coverage_start": effective_coverage_start.date().isoformat(),
            "first_available_date": first.date().isoformat(), "last_available_date": max(actual).date().isoformat(),
            "rows": len(group), "quality_status": status, "configured_source": config.universe_source,
        })
    missing_symbols = sorted(set(config.symbols).difference(symbols))
    if missing_symbols:
        errors.append(f"missing configured symbols: {missing_symbols}")
    quality = {
        "status": "FAILED" if errors else "PASS", "rows": len(panel), "symbol_count": panel["symbol"].nunique(),
        "duplicate_keys": duplicate_keys, "null_cells": null_cells, "errors": errors, "symbols": symbols,
        "calendar_last_open_date": latest_expected.date().isoformat() if latest_expected is not None else None,
        "survivorship_bias_eliminated": False,
    }
    return quality, pd.DataFrame(universe_rows).sort_values("symbol").reset_index(drop=True)
