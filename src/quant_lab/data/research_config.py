from __future__ import annotations

import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.data.symbols import SymbolMapper


@dataclass(frozen=True)
class ResearchUniverseMember:
    symbol: str
    exposure: str
    cross_border: bool
    list_date: str | None = None
    ts_code: str | None = None
    verified_name: str | None = None
    delist_date: str | None = None
    metadata_source: str | None = None
    metadata_evidence_file: str | None = None
    metadata_evidence_sha256: str | None = None
    verification_status: str | None = None
    effective_coverage_rule: str | None = None


@dataclass(frozen=True)
class ResearchDataConfig:
    name: str
    start_date: str
    end_date: str
    members: tuple[ResearchUniverseMember, ...]
    universe_source: str
    survivorship_bias_eliminated: bool
    token_env_var: str
    date_chunk_years: int
    verified_orphan_dates: tuple[str, ...]
    allow_controlled_factor_fill: bool
    minimum_history_days: int
    allow_internal_missing_trading_days: int
    raw_root: str
    processed_root: str
    run_root: str
    tmp_root: str
    schema_version: str
    resolved_payload: dict[str, Any]
    orphan_records: tuple[dict[str, Any], ...] = ()
    evidence_validation: dict[str, Any] = field(default_factory=dict)
    config_sha256: str = ""
    evidence_manifest_sha256: str = ""
    config_path: str = ""

    def __post_init__(self) -> None:
        symbols = [member.symbol for member in self.members]
        if not 8 <= len(symbols) <= 15:
            raise ValueError("research universe must contain 8 to 15 symbols")
        if len(set(symbols)) != len(symbols):
            raise ValueError("research universe contains duplicate symbols")
        for symbol in symbols:
            SymbolMapper.to_tushare(symbol)
        if pd.Timestamp(self.start_date) > pd.Timestamp(self.end_date):
            raise ValueError("research start_date must not exceed end_date")
        if self.token_env_var != "TUSHARE_TOKEN":
            raise ValueError("research data must use TUSHARE_TOKEN")
        if self.date_chunk_years <= 0:
            raise ValueError("date_chunk_years must be positive")
        if self.survivorship_bias_eliminated:
            raise ValueError("static current universe cannot claim survivorship-bias elimination")

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(member.symbol for member in self.members)

    @classmethod
    def from_file(cls, path: str | Path) -> "ResearchDataConfig":
        config_path = Path(path).resolve()
        raw = config_path.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
        dataset, universe = payload["dataset"], payload["universe"]
        project_root = config_path.parents[2]
        validation = _validate_evidence(payload, project_root)
        members = tuple(
            ResearchUniverseMember(
                symbol=item["symbol"], exposure=item["exposure"], cross_border=bool(item["cross_border"]),
                list_date=item["verified_list_date"], ts_code=item["ts_code"],
                verified_name=item["verified_name"], delist_date=item.get("delist_date"),
                metadata_source=item["metadata_source"],
                metadata_evidence_file=item["metadata_evidence_file"],
                metadata_evidence_sha256=item["metadata_evidence_sha256"],
                verification_status=item["verification_status"],
                effective_coverage_rule=item["effective_coverage_rule"],
            )
            for item in universe["symbols"]
        )
        orphan_records = tuple(payload["alignment"]["verified_orphans"])
        return cls(
            name=dataset["name"], start_date=dataset["start_date"], end_date=dataset["end_date"],
            members=members, universe_source=universe["source"],
            survivorship_bias_eliminated=bool(universe["survivorship_bias_eliminated"]),
            token_env_var=payload["provider"]["token_env_var"],
            date_chunk_years=int(payload["provider"].get("date_chunk_years", 1)),
            verified_orphan_dates=tuple(f"{item['ts_code']}:{item['date']}" for item in orphan_records),
            allow_controlled_factor_fill=bool(payload.get("alignment", {}).get("allow_controlled_factor_fill", True)),
            minimum_history_days=int(payload["quality"]["minimum_history_days"]),
            allow_internal_missing_trading_days=int(payload["quality"]["allow_internal_missing_trading_days"]),
            raw_root=payload["paths"]["raw_root"], processed_root=payload["paths"]["processed_root"],
            run_root=payload["paths"]["run_root"], tmp_root=payload["paths"]["tmp_root"],
            schema_version=str(payload["schema_version"]), resolved_payload=payload,
            orphan_records=orphan_records, evidence_validation=validation,
            config_sha256=sha256(raw).hexdigest(),
            evidence_manifest_sha256=payload["alignment"]["evidence_manifest"]["sha256"],
            config_path=str(config_path),
        )


class ResearchEvidenceError(ValueError):
    """Raised before data access when frozen research evidence is invalid."""


def _read_verified_json(project_root: Path, spec: dict[str, Any]) -> tuple[Path, Any]:
    path = (project_root / spec["path"]).resolve()
    if not path.is_file():
        raise ResearchEvidenceError(f"research evidence file missing: {path}")
    raw = path.read_bytes()
    actual = sha256(raw).hexdigest()
    if actual != spec["sha256"]:
        raise ResearchEvidenceError(f"research evidence hash mismatch: {path}")
    return path, json.loads(raw.decode("utf-8"))


def _validate_evidence(payload: dict[str, Any], project_root: Path) -> dict[str, Any]:
    alignment = payload.get("alignment", {})
    manifest_spec = alignment.get("evidence_manifest")
    audit_spec = alignment.get("audit")
    orphan_records = alignment.get("verified_orphans", [])
    if not manifest_spec or not audit_spec:
        raise ResearchEvidenceError("research evidence manifest and audit are required")
    manifest_path, manifest = _read_verified_json(project_root, manifest_spec)
    audit_path, audit = _read_verified_json(project_root, audit_spec)
    if audit.get("evidence_status") != "PASS" or audit.get("allow_config_update") is not True:
        raise ResearchEvidenceError("research evidence audit does not permit config update")

    manifest_hashes = {item["path"]: item["sha256"] for item in manifest.get("evidence_files", [])}
    for relative, expected in manifest_hashes.items():
        path = (manifest_path.parent / relative).resolve()
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != expected:
            raise ResearchEvidenceError(f"frozen evidence manifest entry invalid: {path}")

    metadata_specs = {
        (item["metadata_evidence_file"], item["metadata_evidence_sha256"])
        for item in payload["universe"]["symbols"]
    }
    if len(metadata_specs) != 1:
        raise ResearchEvidenceError("universe members must use one frozen metadata source")
    metadata_file, metadata_hash = next(iter(metadata_specs))
    _, metadata = _read_verified_json(project_root, {"path": metadata_file, "sha256": metadata_hash})
    metadata_map = {item["provider_symbol"]: item for item in metadata}
    if len(metadata_map) != len(payload["universe"]["symbols"]):
        raise ResearchEvidenceError("universe metadata symbol count mismatch")
    for item in payload["universe"]["symbols"]:
        source = metadata_map.get(item["ts_code"])
        records = source.get("records", []) if source else []
        if not source or source.get("rows") != 1 or len(records) != 1:
            raise ResearchEvidenceError(f"official metadata unavailable or ambiguous: {item['ts_code']}")
        record = records[0]
        expected_list_date = pd.Timestamp(str(record["list_date"])).date().isoformat()
        if SymbolMapper.to_tushare(item["symbol"]) != item["ts_code"]:
            raise ResearchEvidenceError(f"configured ts_code mismatch: {item['symbol']}")
        if item["verified_list_date"] != expected_list_date:
            raise ResearchEvidenceError(f"official list_date mismatch: {item['ts_code']}")
        if item["verified_name"] != record["name"] or item["verification_status"] != "VERIFIED":
            raise ResearchEvidenceError(f"official metadata identity mismatch: {item['ts_code']}")

    configured_keys = [f"{item['ts_code']}:{item['date']}" for item in orphan_records]
    if len(configured_keys) != len(set(configured_keys)):
        raise ResearchEvidenceError("duplicate configured orphan key")
    if set(configured_keys) != set(audit.get("verified_orphans", [])):
        raise ResearchEvidenceError("configured orphan set differs from approved audit")
    verified_path = manifest_path.parent / "verified_orphans.json"
    verified_source = json.loads(verified_path.read_text(encoding="utf-8"))
    if set(configured_keys) != set(verified_source.get("verified_orphan_dates", [])):
        raise ResearchEvidenceError("configured orphan set differs from online verification")
    audit_map = {
        f"{item['ts_code']}:{item['date']}": item
        for item in audit.get("mismatches_checked", [])
    }
    for item in orphan_records:
        if item.get("classification") != "VERIFIED_ORPHAN_ADJUSTMENT":
            raise ResearchEvidenceError("configured orphan classification is invalid")
        if item.get("action") != "exclude_adjustment_only_record":
            raise ResearchEvidenceError("configured orphan action is invalid")
        _, evidence = _read_verified_json(
            project_root, {"path": item["evidence_file"], "sha256": item["evidence_sha256"]}
        )
        _, item_audit = _read_verified_json(
            project_root, {"path": item["audit_file"], "sha256": item["audit_sha256"]}
        )
        key = f"{item['ts_code']}:{item['date']}"
        evidence_rows = evidence if isinstance(evidence, list) else [evidence]
        evidence_record = next(
            (row for row in evidence_rows if row.get("symbol") == item["ts_code"] and row.get("target_date") == item["date"]),
            None,
        )
        if not evidence_record or evidence_record.get("verified_orphan_adjustment") is not True:
            raise ResearchEvidenceError(f"configured orphan lacks matching online evidence: {key}")
        if audit_map.get(key, {}).get("classification") != "VERIFIED_ORPHAN_ADJUSTMENT":
            raise ResearchEvidenceError(f"configured orphan lacks approved audit classification: {key}")
        if item_audit.get("evidence_status") != "PASS":
            raise ResearchEvidenceError(f"configured orphan audit is not PASS: {key}")

    return {
        "status": "PASS", "manifest_path": str(manifest_path), "manifest_sha256": manifest_spec["sha256"],
        "audit_path": str(audit_path), "audit_sha256": audit_spec["sha256"],
        "metadata_sha256": metadata_hash, "verified_metadata_count": len(metadata_map),
        "verified_orphan_count": len(configured_keys), "verified_orphan_dates": sorted(configured_keys),
    }
