from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from quant_lab import __version__


RELEASE_LABEL = "v1.1.0-audited"
PACKAGE_VERSION = "1.1.0"
ENGINE_VERSION = "1.1.0-audited"
DATASET_ID = "38cc7be1392c33c1"
DATASET_CONTENT_HASH = (
    "38cc7be1392c33c1eb551e83c705ebf663f91da5464149e81fba192b9a36d45e"
)
EXPERIMENT_IDS = {
    "development": "development-13eca0bbf74d2412",
    "validation": "validation-58e510b2271a9cee",
}
RELEASE_MANIFEST = Path("release/v1.1.0-audited/manifest.json")

COMMITTED_AUDIT_EVIDENCE = (
    "artifacts/diagnostics/research_data_date_mismatch/20210208_targeted_requery.json",
    "artifacts/diagnostics/research_data_date_mismatch/audit_summary.json",
    "artifacts/diagnostics/research_data_date_mismatch/evidence_manifest.json",
    "artifacts/diagnostics/research_data_date_mismatch/phase3a_freeze_record.json",
    "artifacts/diagnostics/research_data_date_mismatch/targeted_requeries.json",
    "artifacts/diagnostics/research_data_date_mismatch/universe_metadata.json",
    "artifacts/diagnostics/research_data_date_mismatch/verified_orphans.json",
    "artifacts/audit/phase4a/_SUCCESS",
    "artifacts/audit/phase4a/lookahead_audit.json",
    "artifacts/audit/phase4a/phase4a_freeze_record.json",
    "artifacts/audit/phase4a/risk_register.csv",
    "artifacts/audit/phase4a/final/final_gate.json",
    "artifacts/audit/phase4a/corporate_actions/corporate_action_audit.json",
    "artifacts/audit/phase4a/corporate_actions/event_book.json",
    "artifacts/audit/phase4a/corporate_actions/event_inventory.csv",
    "artifacts/audit/phase4a/buy_hold/development.json",
    "artifacts/audit/phase4a/buy_hold/validation.json",
    "artifacts/audit/phase4a/stress/development.json",
    "artifacts/audit/phase4a/stress/validation.json",
)

PHASE1B_IDENTITY_MANIFEST = (
    "data/processed/etf_daily/request=4bf1e0b7ace8339a/"
    "dataset=791e013f517c3f0b/manifest.json"
)
COMMITTED_DATA_METADATA = (PHASE1B_IDENTITY_MANIFEST,)

BUNDLED_RELEASE_FILES = (
    "configs/research/etf_momentum_trend_v1.1-audited.json",
    "configs/research/etf_rotation_v1.json",
    PHASE1B_IDENTITY_MANIFEST,
    *COMMITTED_AUDIT_EVIDENCE,
)

LOCAL_REPRODUCTION_FILES = (
    "data/research/etf_rotation_v1/processed/request=7389ca5cff9e5b64/"
    "dataset=38cc7be1392c33c1/_SUCCESS",
    "data/research/etf_rotation_v1/processed/request=7389ca5cff9e5b64/"
    "dataset=38cc7be1392c33c1/manifest.json",
    "outputs/research/etf_momentum_trend_v1.1-audited/"
    "development-13eca0bbf74d2412/_SUCCESS",
    "outputs/research/etf_momentum_trend_v1.1-audited/"
    "development-13eca0bbf74d2412/experiment_manifest.json",
    "outputs/research/etf_momentum_trend_v1.1-audited/"
    "validation-58e510b2271a9cee/_SUCCESS",
    "outputs/research/etf_momentum_trend_v1.1-audited/"
    "validation-58e510b2271a9cee/experiment_manifest.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_allowed_release_data_path(path: str | Path) -> bool:
    normalized = Path(path).as_posix()
    return normalized == "data/README.md" or normalized in COMMITTED_DATA_METADATA


def directory_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(item for item in path.rglob("*") if item.is_file()):
        digest.update(file.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(file.read_bytes())
    return digest.hexdigest()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _record(root: Path, relative_path: str) -> dict:
    path = root / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"release input is missing: {relative_path}")
    return {
        "path": Path(relative_path).as_posix(),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
    }


def _validate_identity(root: Path) -> tuple[dict, dict, dict]:
    final_gate = _read_json(root / "artifacts/audit/phase4a/final/final_gate.json")
    freeze = _read_json(root / "artifacts/audit/phase4a/phase4a_freeze_record.json")
    config = _read_json(root / "configs/research/etf_momentum_trend_v1.1-audited.json")
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    version_match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject)

    checks = {
        "package __version__": (__version__, PACKAGE_VERSION),
        "pyproject version": (
            version_match.group(1) if version_match else None,
            PACKAGE_VERSION,
        ),
        "final gate status": (final_gate.get("status"), "PASSED"),
        "final conclusion": (
            final_gate.get("conclusion"),
            "Phase 4A PASSED / BACKTEST TRUSTWORTHY FOR DAILY-BAR RESEARCH",
        ),
        "research conclusion": (
            final_gate.get("research_conclusion"),
            "BASELINE NOT SUPPORTED",
        ),
        "dataset id": (final_gate.get("phase3a_dataset_id"), DATASET_ID),
        "dataset content hash": (
            final_gate.get("phase3a_content_hash"),
            DATASET_CONTENT_HASH,
        ),
        "engine version": (config.get("engine_version"), ENGINE_VERSION),
        "freeze status": (freeze.get("status"), "FROZEN"),
        "holdout status": (freeze.get("holdout_status"), "LOCKED"),
        "maximum strategy date": (
            freeze.get("maximum_strategy_output_date"),
            "2023-12-29",
        ),
        "development experiment": (
            freeze.get("development_experiment_id"),
            EXPERIMENT_IDS["development"],
        ),
        "validation experiment": (
            freeze.get("validation_experiment_id"),
            EXPERIMENT_IDS["validation"],
        ),
    }
    failures = [
        f"{name}: observed={observed!r}, expected={expected!r}"
        for name, (observed, expected) in checks.items()
        if observed != expected
    ]
    if failures:
        raise RuntimeError("release identity mismatch: " + "; ".join(failures))
    return final_gate, freeze, config


def build_release_manifest(root: str | Path) -> dict:
    root = Path(root).resolve()
    final_gate, freeze, _ = _validate_identity(root)
    payload = {
        "schema_version": "1.0",
        "release_label": RELEASE_LABEL,
        "package_version": PACKAGE_VERSION,
        "engine_version": ENGINE_VERSION,
        "release_date": "2026-07-13",
        "phase3a": {
            "dataset_id": DATASET_ID,
            "content_hash": DATASET_CONTENT_HASH,
            "data_in_git": False,
        },
        "phase4a": {
            "status": final_gate["status"],
            "conclusion": final_gate["conclusion"],
            "research_conclusion": final_gate["research_conclusion"],
            "holdout_status": freeze["holdout_status"],
            "maximum_strategy_output_date": freeze["maximum_strategy_output_date"],
            "experiments": EXPERIMENT_IDS,
        },
        "git_policy": {
            "market_data_in_git": False,
            "generated_experiments_in_git": False,
            "small_audit_evidence_in_git": True,
            "third_party_documents_in_git": False,
        },
        "bundled_files": [_record(root, path) for path in BUNDLED_RELEASE_FILES],
        "local_reproduction_files": [
            _record(root, path) for path in LOCAL_REPRODUCTION_FILES
        ],
    }
    target = root / RELEASE_MANIFEST
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    return payload


def verify_release_manifest(
    root: str | Path, *, require_local_reproduction: bool = False
) -> dict:
    root = Path(root).resolve()
    _validate_identity(root)
    manifest = _read_json(root / RELEASE_MANIFEST)
    expected = {
        "release_label": RELEASE_LABEL,
        "package_version": PACKAGE_VERSION,
        "engine_version": ENGINE_VERSION,
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise RuntimeError(
                f"release manifest {key} mismatch: {manifest.get(key)!r} != {value!r}"
            )

    records = list(manifest.get("bundled_files", []))
    if require_local_reproduction:
        records.extend(manifest.get("local_reproduction_files", []))
    for record in records:
        relative = record.get("path", "")
        path = Path(relative)
        if not relative or path.is_absolute() or ".." in path.parts or "\\" in relative:
            raise RuntimeError(f"unsafe release manifest path: {relative!r}")
        file = root / path
        if not file.is_file():
            raise RuntimeError(f"release manifest file is missing: {relative}")
        if file.stat().st_size != record["size_bytes"]:
            raise RuntimeError(f"release manifest size mismatch: {relative}")
        if sha256_file(file) != record["sha256"]:
            raise RuntimeError(f"release manifest hash mismatch: {relative}")

    return {
        "status": "PASSED",
        "release_label": RELEASE_LABEL,
        "bundled_file_count": len(manifest["bundled_files"]),
        "local_reproduction_checked": require_local_reproduction,
        "local_reproduction_file_count": (
            len(manifest["local_reproduction_files"])
            if require_local_reproduction
            else 0
        ),
    }
