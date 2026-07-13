from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

from quant_lab.data.reliability import sha256_file, write_json


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "artifacts/audit/phase4a"
OUTPUT_ROOT = ROOT / "outputs/research/etf_momentum_trend_v1.1-audited"
HOLDOUT_START = pd.Timestamp("2024-01-01")


def directory_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(item for item in path.rglob("*") if item.is_file()):
        digest.update(file.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(file.read_bytes())
    return digest.hexdigest()


def successful_experiment(split: str) -> Path:
    matches = [
        path for path in OUTPUT_ROOT.glob(f"{split}-*")
        if (path / "_SUCCESS").is_file() and not (path / "FAILED").exists()
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected one successful {split} experiment, found {len(matches)}")
    return matches[0]


def verify_manifest(path: Path) -> None:
    manifest = json.loads((path / "experiment_manifest.json").read_text(encoding="utf-8"))
    for item in manifest["files"]:
        file = path / item["path"]
        if not file.is_file() or sha256_file(file) != item["sha256"]:
            raise RuntimeError(f"experiment manifest mismatch: {file}")


def verify_frozen_identity() -> dict:
    baseline = json.loads((AUDIT / "baseline/frozen_identity.json").read_text(encoding="utf-8-sig"))
    for item in baseline["frozen_files"].values():
        if sha256_file(item["path"]) != item["sha256"]:
            raise RuntimeError(f"frozen file changed: {item['path']}")
    return baseline


def scan_result_dates(paths: list[Path]) -> dict:
    scanned = 0
    maximum = None
    violations = []
    for root in paths:
        for file in sorted(root.iterdir()):
            if file.suffix == ".csv":
                frame = pd.read_csv(file)
            elif file.suffix == ".parquet":
                frame = pd.read_parquet(file)
            else:
                continue
            for column in frame.columns:
                if "date" not in column.lower():
                    continue
                values = pd.to_datetime(frame[column], errors="coerce").dropna()
                if values.empty:
                    continue
                scanned += 1
                value = values.max()
                maximum = value if maximum is None else max(maximum, value)
                if value >= HOLDOUT_START:
                    violations.append({"file": str(file), "column": column, "max_date": value.date().isoformat()})
    if violations:
        raise RuntimeError(f"holdout output violations: {violations}")
    return {
        "date_columns_scanned": scanned,
        "maximum_strategy_output_date": maximum.date().isoformat() if maximum is not None else None,
        "violations": [],
    }


def credential_scan() -> dict:
    pattern = re.compile(
        r"(?i)(?:token|secret|api[_-]?key)\s*[:=]\s*['\"][A-Za-z0-9_-]{32,}['\"]"
    )
    findings = []
    for base in (ROOT / "src", ROOT / "scripts", ROOT / "configs", ROOT / "tests", ROOT / "docs"):
        for file in base.rglob("*"):
            if file.suffix.lower() not in {".py", ".json", ".md", ".toml", ".yaml", ".yml"}:
                continue
            text = file.read_text(encoding="utf-8", errors="ignore")
            if pattern.search(text):
                findings.append(str(file.relative_to(ROOT)))
    if findings:
        raise RuntimeError(f"credential-like literals found in project files: {findings}")
    return {"status": "PASSED", "credential_literals_found": 0}


def temporary_scan() -> dict:
    files = []
    for file in ROOT.rglob("*"):
        if not file.is_file():
            continue
        lowered = file.name.lower()
        if lowered.endswith((".tmp", ".part", ".bak", "~")):
            files.append(str(file.relative_to(ROOT)))
        if ".tmp" in file.parts and "outputs" in file.parts:
            files.append(str(file.relative_to(ROOT)))
    if files:
        raise RuntimeError(f"temporary files remain: {files[:20]}")
    return {"status": "PASSED", "temporary_files_found": 0}


def repeat_run_hashes(experiments: dict[str, Path]) -> dict:
    before = {split: directory_hash(path) for split, path in experiments.items()}
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    for split in experiments:
        subprocess.run(
            [sys.executable, "scripts/run_phase4a_experiment.py", split],
            cwd=ROOT, env=env, check=True, capture_output=True, text=True,
        )
    after = {split: directory_hash(path) for split, path in experiments.items()}
    if before != after:
        raise RuntimeError("repeat-run output hash changed")
    return {split: {"before": before[split], "after": after[split], "match": True} for split in before}


def read_required_passes(experiments: dict[str, Path]) -> None:
    required = [
        AUDIT / "lookahead_audit.json",
        AUDIT / "corporate_actions/corporate_action_audit.json",
        AUDIT / "stress/development.json",
        AUDIT / "stress/validation.json",
        AUDIT / "buy_hold/development.json",
        AUDIT / "buy_hold/validation.json",
    ]
    for path in required:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("status") != "PASSED":
            raise RuntimeError(f"required audit not passed: {path}")
    for path in experiments.values():
        if json.loads((path / "reference_ledger_reconciliation.json").read_text(encoding="utf-8"))["status"] != "PASSED":
            raise RuntimeError(f"reference ledger failed: {path}")
        comparison = json.loads((path / "before_after.json").read_text(encoding="utf-8"))
        if comparison["status"] != "PASSED" or comparison["unexplained"]:
            raise RuntimeError(f"before-after comparison unresolved: {path}")


def verify_test_logs() -> dict:
    unittest_log = AUDIT / "final/unittest.log"
    compile_log = AUDIT / "final/compileall.log"
    if not unittest_log.is_file() or not compile_log.is_file():
        raise RuntimeError("final verification logs are missing")
    raw = unittest_log.read_bytes()
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    match = re.search(r"Ran (\d+) tests", text)
    if not match or not re.search(r"\nOK\s*$", text):
        raise RuntimeError("unittest final log is not PASS")
    if compile_log.read_text(encoding="utf-8-sig", errors="replace").strip() != "compileall_status=PASSED":
        raise RuntimeError("compileall final log is not PASS")
    return {"unittest_count": int(match.group(1)), "unittest_status": "PASSED", "compileall_status": "PASSED"}


def main() -> None:
    final_dir = AUDIT / "final"
    final_dir.mkdir(parents=True, exist_ok=True)
    experiments = {split: successful_experiment(split) for split in ("development", "validation")}
    for path in experiments.values():
        verify_manifest(path)
    frozen = verify_frozen_identity()
    read_required_passes(experiments)
    risks = pd.read_csv(AUDIT / "risk_register.csv")
    open_serious = risks.loc[
        risks["severity"].isin(["BLOCKER", "CRITICAL"]) & (risks["status"] != "CLOSED")
    ]
    if len(open_serious):
        raise RuntimeError("BLOCKER/CRITICAL risks remain open")
    date_scan = scan_result_dates(list(experiments.values()))
    credential = credential_scan()
    temporary = temporary_scan()
    repeat = repeat_run_hashes(experiments)
    tests = verify_test_logs()
    performances = {
        split: json.loads((path / "performance.json").read_text(encoding="utf-8"))
        for split, path in experiments.items()
    }
    gate = {
        "status": "PASSED",
        "conclusion": "Phase 4A PASSED / BACKTEST TRUSTWORTHY FOR DAILY-BAR RESEARCH",
        "research_conclusion": "BASELINE NOT SUPPORTED",
        "engine_version": "1.1.0-audited",
        "phase3a_dataset_id": frozen["phase3a_dataset_id"],
        "phase3a_content_hash": frozen["phase3a_content_hash"],
        "experiments": {split: path.name for split, path in experiments.items()},
        "performance": performances,
        "date_scan": date_scan,
        "credential_scan": credential,
        "temporary_scan": temporary,
        "repeat_run_hashes": repeat,
        "verification": tests,
        "open_blocker_or_critical_risks": 0,
    }
    write_json(final_dir / "final_gate.json", gate)
    freeze_record = {
        "status": "FROZEN",
        "engine_version": "1.1.0-audited",
        "dataset_id": frozen["phase3a_dataset_id"],
        "dataset_content_hash": frozen["phase3a_content_hash"],
        "development_experiment_id": experiments["development"].name,
        "validation_experiment_id": experiments["validation"].name,
        "holdout_status": "LOCKED",
        "maximum_strategy_output_date": date_scan["maximum_strategy_output_date"],
        "final_gate_sha256": sha256_file(final_dir / "final_gate.json"),
    }
    write_json(AUDIT / "phase4a_freeze_record.json", freeze_record)
    manifest_files = sorted(path for path in AUDIT.rglob("*") if path.is_file() and path.name not in {"phase4a_manifest.json", "_SUCCESS"})
    external_deliverables = sorted((ROOT / "docs/phase4a").glob("*.md")) + [
        Path("D:/codex/docs/quant-phase4a-final-report.md")
    ]
    write_json(AUDIT / "phase4a_manifest.json", {
        "status": "PASSED",
        "files": [
            {"path": path.relative_to(AUDIT).as_posix(), "sha256": sha256_file(path), "size_bytes": path.stat().st_size}
            for path in manifest_files
        ],
        "deliverables": [
            {"path": str(path), "sha256": sha256_file(path), "size_bytes": path.stat().st_size}
            for path in external_deliverables
        ],
    })
    (AUDIT / "_SUCCESS").write_text(
        "Phase 4A PASSED / BACKTEST TRUSTWORTHY FOR DAILY-BAR RESEARCH\n", encoding="ascii"
    )
    print(json.dumps(gate, ensure_ascii=False))


if __name__ == "__main__":
    main()
