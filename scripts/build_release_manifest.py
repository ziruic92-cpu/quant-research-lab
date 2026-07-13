from __future__ import annotations

import json
from pathlib import Path

from quant_lab.release import RELEASE_MANIFEST, build_release_manifest


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    payload = build_release_manifest(ROOT)
    print(json.dumps({
        "status": "PASSED",
        "release_label": payload["release_label"],
        "manifest": str(ROOT / RELEASE_MANIFEST),
        "bundled_file_count": len(payload["bundled_files"]),
        "local_reproduction_file_count": len(payload["local_reproduction_files"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
