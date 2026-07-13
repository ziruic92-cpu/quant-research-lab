from __future__ import annotations

import argparse
import json
from pathlib import Path

from quant_lab.audit.lookahead import scan_strategy_paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Phase 4A strategy paths for look-ahead constructs.")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    output = root / "artifacts/audit/phase4a/lookahead_audit.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    result = scan_strategy_paths(root)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"status={result['status']} findings={result['finding_count']} output={output}")
    return 0 if result["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
