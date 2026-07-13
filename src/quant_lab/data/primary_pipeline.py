from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from quant_lab.data.primary_config import PrimaryDataConfig
from quant_lab.data.providers import MarketDataRequest
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, write_json
from quant_lab.data.source_store import SourceSnapshot, SourceSnapshotStore
from quant_lab.data.symbols import SymbolMapper
from quant_lab.data.tdx_validator import TdxQuantETFValidator, TdxValidationConfig
from quant_lab.data.tushare_normalization import TUSHARE_PROCESSED_COLUMNS, TushareETFNormalizer


@dataclass(frozen=True)
class PrimaryDataset:
    dataset_id: str
    content_hash: str
    directory: Path
    panel: pd.DataFrame
    quality: dict[str, Any]
    manifest: dict[str, Any]
    run_report_path: Path
    cache_type: str


class TusharePrimaryPipeline:
    """Formal Phase 1B primary pipeline with deterministic raw rebuild."""

    def __init__(self, config: PrimaryDataConfig, *, project_root: str | Path = ".",
                 provider: TushareETFProvider | None = None, validator: TdxQuantETFValidator | None = None,
                 optional_checker: Any | None = None) -> None:
        self.config, self.root = config, Path(project_root).resolve()
        self.provider = provider or TushareETFProvider(token_env_var=config.token_env_var)
        self.validator = validator or TdxQuantETFValidator(
            TdxValidationConfig(config.sample_size, config.absolute_tolerance,
                                config.relative_tolerance, config.rounding_policy))
        self.optional_checker = optional_checker
        self.store = SourceSnapshotStore(self._path(config.raw_root), self._path(config.tmp_root))

    def run(self, *, refresh: bool = False, offline: bool = False, force_rebuild: bool = False) -> PrimaryDataset:
        request = MarketDataRequest(self.config.symbols, self.config.start_date, self.config.end_date, adjustment="qfq")
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
        run_dir = self._path(self.config.run_root) / f"run={run_id}"; run_dir.mkdir(parents=True)
        report_path = run_dir / "quality_report.json"
        request_id = sha256_bytes(canonical_json(self.config.to_dict()))[:16]
        latest = self._path(self.config.processed_root) / f"request={request_id}" / "latest.json"
        if latest.exists() and not refresh and not force_rebuild and not offline:
            dataset_id = json.loads(latest.read_text(encoding="utf-8"))["dataset_id"]
            return self._load(latest.parent / f"dataset={dataset_id}", report_path, "PROCESSED_CACHE")
        try:
            snapshots, statuses = self._sources(request, refresh, offline)
            panels, anchors = [], {}
            for symbol in request.symbols:
                code = SymbolMapper.to_tushare(symbol)
                daily, adj = snapshots[("fund_daily", code)], snapshots[("fund_adj", code)]
                result = TushareETFNormalizer().normalize_symbol(daily, adj, self.config.schema_version)
                panels.append(result.panel); anchors[symbol] = {"date": result.anchor_date, "factor": result.anchor_factor}
            panel = pd.concat(panels, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)
            calendar = snapshots[("trade_cal", "SSE")].frame
            quality = _quality(panel, calendar, request)
            if quality["status"] == "FAILED":
                raise ValueError(f"Tushare primary quality failed: {quality['errors']}")
            panel_bytes = panel.to_csv(index=False, lineterminator="\n", float_format="%.12g").encode()
            deterministic = {"schema_version": self.config.schema_version, "normalizer": "1.0",
                             "formula": "qfq_fixed_anchor_v1", "anchors": anchors,
                             "source_snapshot_ids": sorted(s.snapshot_id for s in snapshots.values())}
            content_hash = sha256_bytes(panel_bytes + canonical_json(deterministic))
            dataset_id = content_hash[:16]
            target = latest.parent / f"dataset={dataset_id}"
            if not target.exists():
                with atomic_directory(target, self._path(self.config.tmp_root)) as temp:
                    (temp / "price_panel.csv").write_bytes(panel_bytes)
                    write_json(temp / "quality_report.json", quality)
                    lineage = {"source_snapshots": [{"provider": s.provider, "interface": s.interface,
                                "symbol": s.symbol, "snapshot_id": s.snapshot_id} for s in snapshots.values()]}
                    write_json(temp / "lineage.json", lineage)
                    files = [temp / "price_panel.csv", temp / "quality_report.json", temp / "lineage.json"]
                    manifest = {"dataset_id": dataset_id, "content_hash": content_hash, "primary_provider": "Tushare",
                                "resolved_config": {k: v for k, v in self.config.to_dict().items() if k != "token_env_var"},
                                "credential_source": "environment",
                                "credential_present": True, "field_units": {"prices": "CNY", "volume": "share",
                                "amount": "CNY", "source_vol": "hand", "source_amount": "thousand_CNY"},
                                "adjustment_method": "qfq_fixed_anchor_v1", "anchors": anchors, **deterministic,
                                "files": [{"path": f.name, "sha256": sha256_file(f), "size_bytes": f.stat().st_size} for f in files]}
                    write_json(temp / "manifest.json", manifest)
            write_json(latest, {"dataset_id": dataset_id})
            dataset = self._load(target, report_path, "RAW_REBUILD" if offline else "ONLINE_BUILD")
            validation = {"status": "NOT_RUN"} if offline else self.validator.validate(dataset.panel)
            optional = {"status": "NOT_RUN"} if offline else self._optional(request)
            gate = "PASSED" if validation["status"] in {"PASS", "PASS_WITH_WARNINGS"} else "NOT_PASSED"
            run_report = {"status": dataset.quality["status"], "phase1b_gate": gate, "offline_mode": offline,
                          "cache_type": dataset.cache_type, "content_hash": content_hash,
                          "request_status": statuses, "provider_status": {"tushare_primary": "PASS",
                          "tdxquant_validator": validation["status"], "eastmoney_optional": optional["status"]},
                          "tdxquant_validation": validation, "eastmoney_optional": optional}
            write_json(report_path, run_report)
            return PrimaryDataset(**{**dataset.__dict__, "run_report_path": report_path})
        except Exception as exc:
            write_json(report_path, {"status": "FAILED", "phase1b_gate": "NOT_PASSED", "offline_mode": offline,
                                     "exception_type": type(exc).__name__, "error": str(exc)})
            raise

    def _sources(self, request: MarketDataRequest, refresh: bool, offline: bool):
        snapshots, statuses = {}, []
        keys = [(interface, SymbolMapper.to_tushare(symbol), symbol) for symbol in request.symbols
                for interface in ("fund_daily", "fund_adj")] + [("trade_cal", "SSE", "SSE")]
        for interface, provider_symbol, internal in keys:
            snapshot = None if refresh else self.store.find("tushare", interface, provider_symbol, request)
            if snapshot is None:
                if offline:
                    raise FileNotFoundError(f"offline raw snapshot missing: {interface}/{provider_symbol}")
                response = self.provider.fetch_calendar(request) if interface == "trade_cal" else self.provider.fetch_source(request, internal, interface)
                snapshot = self.store.write(response, request, "tushare", self.provider.version)
                source, attempts = "NETWORK", response.attempts
            else:
                source, attempts = "RAW_SNAPSHOT", 0
            snapshots[(interface, provider_symbol)] = snapshot
            statuses.append({"provider": "tushare", "interface": interface, "symbol": provider_symbol,
                             "status": "PASS", "attempts": attempts, "source": source,
                             "snapshot_id": snapshot.snapshot_id, "rows": len(snapshot.frame)})
        return snapshots, statuses

    def _optional(self, request):
        if "akshare_eastmoney" not in self.config.optional_cross_checks:
            return {"status": "NOT_RUN"}
        try:
            if self.optional_checker is None:
                from quant_lab.data.providers import AkShareEtfProvider
                self.optional_checker = AkShareEtfProvider(max_attempts=1)
            self.optional_checker.fetch_source_bars(request, request.symbols[0], "none")
            return {"status": "PASS"}
        except Exception as exc:
            return {"status": "FAILED", "warning": f"optional Eastmoney unavailable: {type(exc).__name__}"}

    def _load(self, directory, report_path, cache_type):
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        for record in manifest["files"]:
            if sha256_file(directory / record["path"]) != record["sha256"]:
                raise ValueError("processed file hash mismatch")
        panel = pd.read_csv(directory / "price_panel.csv", parse_dates=["date"], dtype={"symbol": str})
        quality = json.loads((directory / "quality_report.json").read_text(encoding="utf-8"))
        return PrimaryDataset(manifest["dataset_id"], manifest["content_hash"], directory, panel, quality,
                              manifest, report_path, cache_type)

    def _path(self, value):
        path = Path(value); return path if path.is_absolute() else self.root / path


def _quality(panel: pd.DataFrame, calendar: pd.DataFrame, request: MarketDataRequest) -> dict[str, Any]:
    errors = []
    if panel.columns.tolist() != TUSHARE_PROCESSED_COLUMNS: errors.append("schema mismatch")
    if panel.duplicated(["date", "symbol"]).any(): errors.append("duplicate date-symbol")
    if panel.isna().any().any(): errors.append("null values")
    for col in ["raw_open", "raw_high", "raw_low", "raw_close", "adj_factor", "normalized_adj_factor",
                "adj_open", "adj_high", "adj_low", "adj_close"]:
        if (pd.to_numeric(panel[col]) <= 0).any(): errors.append(f"non-positive {col}")
    for prefix in ["raw", "adj"]:
        open_, high, low, close = (pd.to_numeric(panel[f"{prefix}_{part}"]) for part in ["open","high","low","close"])
        if (high < pd.concat([open_, close], axis=1).max(axis=1)).any(): errors.append(f"invalid {prefix} high")
        if (low > pd.concat([open_, close], axis=1).min(axis=1)).any(): errors.append(f"invalid {prefix} low")
        if (high < low).any(): errors.append(f"invalid {prefix} high-low")
    expected = set(pd.to_datetime(calendar.loc[pd.to_numeric(calendar["is_open"]) == 1, "cal_date"].astype(str)))
    symbols = {}
    for symbol, group in panel.groupby("symbol"):
        actual = set(pd.to_datetime(group["date"])); missing = sorted(expected.difference(actual))
        if missing: errors.append(f"{symbol} missing trading dates")
        symbols[str(symbol)] = {"status": "FAILED" if missing else "PASS", "rows": len(group),
                                "missing_trading_dates": [d.date().isoformat() for d in missing]}
    return {"status": "FAILED" if errors else "PASS", "rows": len(panel), "symbols": symbols, "errors": errors,
            "duplicate_keys": int(panel.duplicated(["date", "symbol"]).sum()),
            "null_cells": int(panel.isna().sum().sum())}
