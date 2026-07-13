from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from quant_lab.release import (
    COMMITTED_AUDIT_EVIDENCE,
    is_allowed_release_data_path,
    verify_release_manifest,
)


ROOT = Path(__file__).resolve().parents[1]
MAX_COMMIT_FILE_BYTES = 5 * 1024 * 1024
BINARY_SUFFIXES = {".docx", ".jpg", ".jpeg", ".parquet", ".pdf", ".png"}
CREDENTIAL_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:tushare_token|api[_-]?key|client_secret|access_token)\b"
        r"\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{24,}"
    ),
)


def candidate_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
    )
    if result.returncode == 0:
        return [
            Path(value.decode("utf-8"))
            for value in result.stdout.split(b"\0")
            if value
        ]

    excluded_parts = {".git", ".pytest_cache", "__pycache__", "outputs"}
    candidates = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in excluded_parts or part.endswith(".egg-info") for part in relative.parts):
            continue
        if path.suffix == ".pyc":
            continue
        candidates.append(relative)
    return sorted(candidates)


def verify_repository_candidates() -> dict:
    candidates = candidate_files()
    allowed_artifacts = {Path(path).as_posix() for path in COMMITTED_AUDIT_EVIDENCE}
    failures: list[str] = []
    credential_findings: list[str] = []
    total_bytes = 0

    for relative in candidates:
        path = ROOT / relative
        normalized = relative.as_posix()
        if not path.is_file():
            continue
        total_bytes += path.stat().st_size
        if path.stat().st_size > MAX_COMMIT_FILE_BYTES:
            failures.append(f"candidate file exceeds 5 MiB: {normalized}")
        if normalized.startswith("data/") and not is_allowed_release_data_path(
            normalized
        ):
            failures.append(f"market data must not enter Git: {normalized}")
        if normalized.startswith("artifacts/") and normalized not in allowed_artifacts:
            failures.append(f"artifact is not on the release allowlist: {normalized}")
        if normalized.startswith("docs/reading_materials/") and normalized != "docs/reading_materials/MANIFEST.md":
            failures.append(f"downloaded reading material must not enter Git: {normalized}")
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            failures.append(f"release text file is not UTF-8: {normalized}")
            continue
        for pattern in CREDENTIAL_PATTERNS:
            if pattern.search(text):
                credential_findings.append(normalized)
                break

    if credential_findings:
        failures.append(
            "credential-like literals found: " + ", ".join(sorted(credential_findings))
        )
    if failures:
        raise RuntimeError("release repository gate failed: " + "; ".join(failures))
    return {
        "status": "PASSED",
        "candidate_file_count": len(candidates),
        "candidate_size_bytes": total_bytes,
        "credential_literals_found": 0,
        "oversized_files_found": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-local-audit", action="store_true")
    args = parser.parse_args()
    payload = {
        "repository": verify_repository_candidates(),
        "manifest": verify_release_manifest(
            ROOT, require_local_reproduction=args.require_local_audit
        ),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
