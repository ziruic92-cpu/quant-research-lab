"""Deterministic final hash and credential-literal checks for Phase 1B."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from quant_lab.data.reliability import canonical_json


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data/processed/etf_daily/request=4bf1e0b7ace8339a/dataset=791e013f517c3f0b"


def check_hashes() -> int:
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    deterministic = {
        key: manifest[key]
        for key in ("schema_version", "normalizer", "formula", "anchors", "source_snapshot_ids")
    }
    calculated = hashlib.sha256(
        (DATASET / "price_panel.csv").read_bytes() + canonical_json(deterministic)
    ).hexdigest()
    print(f"dataset_id={manifest['dataset_id']}")
    print(f"manifest_content_hash={manifest['content_hash']}")
    print(f"calculated_content_hash={calculated}")
    print(f"content_hash_match={calculated == manifest['content_hash']}")
    print(f"success_marker={(DATASET / '_SUCCESS').exists()}")
    file_matches = []
    for item in manifest["files"]:
        path = DATASET / item["path"]
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        matched = actual == item["sha256"]
        file_matches.append(matched)
        print(f"file={item['path']} match={matched} sha256={actual}")
    passed = (
        manifest["dataset_id"] == "791e013f517c3f0b"
        and manifest["content_hash"] == "791e013f517c3f0b05a6af5d4e69a1008f8eb339d5a03266702badd6525a56c5"
        and calculated == manifest["content_hash"]
        and all(file_matches)
        and (DATASET / "_SUCCESS").exists()
    )
    return 0 if passed else 1


def check_credentials() -> int:
    roots = [ROOT / name for name in ("src", "tests", "scripts", "configs", "docs")]
    suffixes = {".py", ".json", ".md", ".toml", ".yaml", ".yml", ".txt"}
    files = sorted({path for base in roots for path in base.rglob("*") if path.is_file() and path.suffix.lower() in suffixes})
    pattern = re.compile(r"(?i)(?:TUSHARE_TOKEN|token)\s*[:=]\s*['\"]?[0-9a-f]{32,}['\"]?")
    hits = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if pattern.search(line) and "token_env_var" not in line:
                hits.append(f"{path.relative_to(ROOT)}:{number}")
    print(f"files_scanned={len(files)}")
    print(f"credential_literal_hits={len(hits)}")
    for hit in hits:
        print(f"hit={hit}")
    return 1 if hits else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=("hashes", "credentials"))
    args = parser.parse_args()
    return check_hashes() if args.check == "hashes" else check_credentials()


if __name__ == "__main__":
    raise SystemExit(main())
