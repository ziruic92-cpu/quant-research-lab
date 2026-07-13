from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from quant_lab.data.research_config import ResearchDataConfig, ResearchEvidenceError


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/research/etf_rotation_v1.json"
EVIDENCE = ROOT / "artifacts/diagnostics/research_data_date_mismatch"


class ResearchEvidenceConfigTest(unittest.TestCase):
    def staged(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        config_dir = root / "configs/research"
        evidence_dir = root / "artifacts/diagnostics/research_data_date_mismatch"
        config_dir.mkdir(parents=True)
        evidence_dir.mkdir(parents=True)
        shutil.copy2(CONFIG, config_dir / CONFIG.name)
        for name in (
            "evidence_manifest.json", "audit_summary.json", "20210208_targeted_requery.json",
            "targeted_requeries.json", "verified_orphans.json", "universe_metadata.json",
        ):
            shutil.copy2(EVIDENCE / name, evidence_dir / name)
        self.addCleanup(temp.cleanup)
        return root, config_dir / CONFIG.name, evidence_dir

    @staticmethod
    def rewrite_json(path: Path, value) -> str:
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_frozen_production_config_validates_four_orphans(self):
        config = ResearchDataConfig.from_file(CONFIG)
        self.assertEqual(config.evidence_validation["status"], "PASS")
        self.assertEqual(config.evidence_validation["verified_metadata_count"], 10)
        self.assertEqual(config.evidence_validation["verified_orphan_count"], 4)

    def test_missing_evidence_file_fails(self):
        _, config, evidence = self.staged()
        (evidence / "targeted_requeries.json").unlink()
        with self.assertRaises(ResearchEvidenceError):
            ResearchDataConfig.from_file(config)

    def test_evidence_hash_mismatch_fails(self):
        _, config, _ = self.staged()
        payload = json.loads(config.read_text(encoding="utf-8"))
        payload["alignment"]["verified_orphans"][0]["evidence_sha256"] = "0" * 64
        self.rewrite_json(config, payload)
        with self.assertRaises(ResearchEvidenceError):
            ResearchDataConfig.from_file(config)

    def test_audit_status_and_permission_are_enforced(self):
        for field, value in (("evidence_status", "FAILED"), ("allow_config_update", False)):
            with self.subTest(field=field):
                _, config, evidence = self.staged()
                audit_path = evidence / "audit_summary.json"
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                audit[field] = value
                audit_hash = self.rewrite_json(audit_path, audit)
                payload = json.loads(config.read_text(encoding="utf-8"))
                payload["alignment"]["audit"]["sha256"] = audit_hash
                for orphan in payload["alignment"]["verified_orphans"]:
                    orphan["audit_sha256"] = audit_hash
                self.rewrite_json(config, payload)
                with self.assertRaises(ResearchEvidenceError):
                    ResearchDataConfig.from_file(config)

    def test_orphan_symbol_date_and_classification_mismatch_fail(self):
        mutations = (("ts_code", "510300.SH"), ("date", "2021-02-09"), ("classification", "UNRESOLVED"))
        for field, value in mutations:
            with self.subTest(field=field):
                _, config, _ = self.staged()
                payload = json.loads(config.read_text(encoding="utf-8"))
                payload["alignment"]["verified_orphans"][0][field] = value
                self.rewrite_json(config, payload)
                with self.assertRaises(ResearchEvidenceError):
                    ResearchDataConfig.from_file(config)

    def test_official_list_date_mismatch_fails(self):
        _, config, _ = self.staged()
        payload = json.loads(config.read_text(encoding="utf-8"))
        payload["universe"]["symbols"][0]["verified_list_date"] = "2012-05-29"
        self.rewrite_json(config, payload)
        with self.assertRaises(ResearchEvidenceError):
            ResearchDataConfig.from_file(config)

    def test_modified_manifest_entry_fails(self):
        _, config, evidence = self.staged()
        path = evidence / "universe_metadata.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(ResearchEvidenceError):
            ResearchDataConfig.from_file(config)


if __name__ == "__main__":
    unittest.main()
