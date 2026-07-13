from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import pandas as pd

from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.research_config import ResearchDataConfig, ResearchUniverseMember
from quant_lab.data.research_pipeline import ResearchDataPipeline, research_quality


SYMBOLS = ("510300", "510500", "510050", "512100", "512880", "512660", "512480", "518880")


class FakeResearchTushare:
    def __init__(self) -> None:
        self.calls = []

    def fund_daily(self, **kwargs):
        self.calls.append(("fund_daily", kwargs))
        dates = ["20231229", "20240102", "20240103", "20240104", "20240105"]
        dates = [date for date in dates if kwargs["start_date"] <= date <= kwargs["end_date"]]
        if kwargs["ts_code"] == "510500.SH":
            dates = [date for date in dates if date >= "20240104"]
        return pd.DataFrame(
            {
                "ts_code": [kwargs["ts_code"]] * len(dates), "trade_date": dates,
                "open": [10.0 + i for i in range(len(dates))],
                "high": [11.0 + i for i in range(len(dates))],
                "low": [9.0 + i for i in range(len(dates))],
                "close": [10.5 + i for i in range(len(dates))],
                "vol": [1000.0] * len(dates), "amount": [10000.0] * len(dates),
            }
        )

    def fund_adj(self, **kwargs):
        self.calls.append(("fund_adj", kwargs))
        dates = ["20231229", "20240102", "20240103", "20240104", "20240105"]
        dates = [date for date in dates if kwargs["start_date"] <= date <= kwargs["end_date"]]
        if kwargs["ts_code"] == "510500.SH":
            dates = [date for date in dates if date >= "20240104"]
        return pd.DataFrame({"ts_code": [kwargs["ts_code"]] * len(dates), "trade_date": dates, "adj_factor": [1.0] * len(dates)})

    def trade_cal(self, **kwargs):
        self.calls.append(("trade_cal", kwargs))
        return pd.DataFrame(
            {"exchange": ["SSE"] * 6,
             "cal_date": ["20231229", "20240101", "20240102", "20240103", "20240104", "20240105"],
             "is_open": [1, 0, 1, 1, 1, 1]}
        )


class OrphanAdjustmentTushare(FakeResearchTushare):
    def fund_daily(self, **kwargs):
        frame = super().fund_daily(**kwargs)
        if kwargs["ts_code"] == "510300.SH":
            frame = frame.loc[frame["trade_date"] != "20240103"].reset_index(drop=True)
        return frame


def research_config(root: Path) -> ResearchDataConfig:
    members = tuple(ResearchUniverseMember(symbol, f"exposure-{symbol}", False) for symbol in SYMBOLS)
    payload = {"dataset": {"name": "test"}, "universe": [member.__dict__ for member in members]}
    return ResearchDataConfig(
        "test", "2023-12-29", "2024-01-05", members, "predeclared-test", False,
        "TUSHARE_TOKEN", 1, (), True, 2, 0, str(root / "research_raw"), str(root / "research_processed"),
        str(root / "research_runs"), str(root / "research_tmp"), "3.0-research-test", payload,
    )


class ResearchDataPipelineTest(unittest.TestCase):
    def test_configured_orphan_missing_from_source_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = replace(research_config(root), verified_orphan_dates=("510300.SH:2024-01-03",))
            pipeline = ResearchDataPipeline(
                config, project_root=root, provider=TushareETFProvider(client=FakeResearchTushare())
            )
            with self.assertRaisesRegex(ValueError, "configured and observed verified orphan sets differ"):
                pipeline.run(refresh=True)

    def test_alignment_failure_report_is_structured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = ResearchDataPipeline(
                research_config(root), project_root=root,
                provider=TushareETFProvider(client=OrphanAdjustmentTushare()),
            )
            with self.assertRaises(ValueError):
                pipeline.run(refresh=True)
            reports = list((root / "research_runs").glob("run=*/quality_report.json"))
            self.assertEqual(len(reports), 1)
            report = json.loads(reports[0].read_text(encoding="utf-8"))
            details = report["date_alignment_failure"]
            self.assertEqual(details["symbol"], "510300.SH")
            self.assertEqual(details["right_only_dates"], ["2024-01-03"])
            self.assertEqual(len(details["daily_request_segments"]), 2)
            self.assertTrue(details["daily_snapshot_path"])

    def test_dynamic_listing_coverage_and_independent_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frozen_phase1 = root / "phase1_processed"
            frozen_phase1.mkdir()
            marker = frozen_phase1 / "DO_NOT_TOUCH"
            marker.write_text("frozen", encoding="utf-8")
            client = FakeResearchTushare()
            pipeline = ResearchDataPipeline(
                research_config(root), project_root=root, provider=TushareETFProvider(client=client)
            )
            dataset = pipeline.run(refresh=True)
            self.assertEqual(dataset.quality["status"], "PASS")
            self.assertEqual(dataset.quality["symbols"]["510500"]["first_available_date"], "2024-01-04")
            self.assertEqual(dataset.quality["symbols"]["510500"]["missing_trading_dates"], [])
            self.assertTrue((dataset.directory / "_SUCCESS").exists())
            self.assertEqual(marker.read_text(encoding="utf-8"), "frozen")
            self.assertNotIn("phase1_processed", str(dataset.directory))

    def test_internal_missing_date_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = FakeResearchTushare()
            pipeline = ResearchDataPipeline(
                research_config(root), project_root=root, provider=TushareETFProvider(client=client)
            )
            dataset = pipeline.run(refresh=True)
            panel = dataset.panel.drop(
                dataset.panel[(dataset.panel["symbol"] == "510300") & (dataset.panel["date"] == pd.Timestamp("2024-01-03"))].index
            )
            calendar = client.trade_cal()
            quality, _ = research_quality(panel, calendar, research_config(root))
            self.assertEqual(quality["status"], "FAILED")
            self.assertIn("2024-01-03", quality["symbols"]["510300"]["missing_trading_dates"])

    def test_offline_raw_rebuild_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = FakeResearchTushare()
            pipeline = ResearchDataPipeline(
                research_config(root), project_root=root, provider=TushareETFProvider(client=client)
            )
            online = pipeline.run(refresh=True)
            calls = len(client.calls)
            daily_snapshots = list((root / "research_raw/tushare/fund_daily/symbol=510300.SH").glob("snapshot=*"))
            metadata = json.loads((daily_snapshots[0] / "source_metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(len(metadata["request_segments"]), 2)
            shutil.rmtree(root / "research_processed")
            offline = pipeline.run(offline=True, force_rebuild=True)
            self.assertEqual(len(client.calls), calls)
            self.assertEqual(online.content_hash, offline.content_hash)
            report = json.loads(offline.run_report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["cache_type"], "RAW_REBUILD")
            self.assertEqual(report["network_attempts"], 0)
            self.assertTrue(all(item["source"] == "RAW_SNAPSHOT" for item in report["request_status"]))


if __name__ == "__main__":
    unittest.main()
