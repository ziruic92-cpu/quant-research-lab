from __future__ import annotations

import json
import unittest
from pathlib import Path

import quant_lab
from quant_lab.release import (
    DATASET_ID,
    EXPERIMENT_IDS,
    PACKAGE_VERSION,
    PHASE1B_IDENTITY_MANIFEST,
    RELEASE_MANIFEST,
    is_allowed_release_data_path,
    verify_release_manifest,
)


ROOT = Path(__file__).resolve().parents[1]


class ReleaseGateTest(unittest.TestCase):
    def test_package_and_release_manifest_versions_match(self):
        manifest = json.loads((ROOT / RELEASE_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(quant_lab.__version__, PACKAGE_VERSION)
        self.assertEqual(manifest["package_version"], PACKAGE_VERSION)
        self.assertEqual(manifest["phase3a"]["dataset_id"], DATASET_ID)
        self.assertEqual(manifest["phase4a"]["experiments"], EXPERIMENT_IDS)

    def test_portable_release_manifest_verifies_without_market_data(self):
        result = verify_release_manifest(ROOT, require_local_reproduction=False)
        self.assertEqual(result["status"], "PASSED")
        self.assertFalse(result["local_reproduction_checked"])

    def test_release_data_allowlist_is_limited_to_identity_metadata(self):
        self.assertTrue(is_allowed_release_data_path("data/README.md"))
        self.assertTrue(is_allowed_release_data_path(PHASE1B_IDENTITY_MANIFEST))
        self.assertFalse(is_allowed_release_data_path("data/processed/price_panel.csv"))
        self.assertFalse(is_allowed_release_data_path("data/research/panel.parquet"))


if __name__ == "__main__":
    unittest.main()
