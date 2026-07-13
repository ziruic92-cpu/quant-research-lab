from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from quant_lab.data.calendar import StaticTradingCalendar
from quant_lab.data.config import ETFDataConfig
from quant_lab.data.normalization import ETFBarNormalizer, PROCESSED_PRICE_COLUMNS
from quant_lab.data.pipeline import ETFDataPipeline
from quant_lab.data.providers import AkShareEtfProvider, MarketDataError, MarketDataRequest, SourceBarsResponse
from quant_lab.data.quality_v2 import build_processed_quality_report
from quant_lab.data.raw import RawSnapshotWriter
from quant_lab.data.reliability import atomic_directory, git_state


def source_frame(dates=("2024-01-02", "2024-01-03"), base=10.0, extra=True):
    frame = pd.DataFrame(
        {
            "日期": list(dates),
            "开盘": [base + i for i in range(len(dates))],
            "收盘": [base + 0.2 + i for i in range(len(dates))],
            "最高": [base + 0.5 + i for i in range(len(dates))],
            "最低": [base - 0.2 + i for i in range(len(dates))],
            "成交量": [1000 + 100 * i for i in range(len(dates))],
            "成交额": [10200.0 + 1000 * i for i in range(len(dates))],
        }
    )
    if extra:
        frame["涨跌幅"] = [1.0] * len(frame)
    return frame


class FakeAkShareClient:
    __version__ = "test-client"

    def __init__(self, raw_dates=("2024-01-02", "2024-01-03")):
        self.raw_dates = raw_dates
        self.calls = []

    def fund_etf_hist_em(self, **kwargs):
        self.calls.append(kwargs)
        base = 100.0 if kwargs["adjust"] == "" else 10.0
        return source_frame(self.raw_dates, base=base)


class RetryClient:
    __version__ = "retry-test"

    def __init__(self, failures, exception_factory=lambda: TimeoutError("temporary timeout")):
        self.failures = failures
        self.exception_factory = exception_factory
        self.calls = 0

    def fund_etf_hist_em(self, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exception_factory()
        return source_frame()


def make_config(root: Path, dates=("2024-01-01", "2024-01-04")) -> ETFDataConfig:
    return ETFDataConfig.from_dict(
        {
            "provider": "akshare_etf",
            "symbols": ["510300", "510500"],
            "start_date": dates[0],
            "end_date": dates[1],
            "adjust": "qfq",
            "schema_version": "2.0",
            "paths": {
                "raw_root": str(root / "raw"),
                "processed_root": str(root / "processed"),
                "run_root": str(root / "runs"),
                "tmp_root": str(root / "tmp"),
            },
            "retry": {"max_attempts": 3, "initial_backoff": 1, "backoff_multiplier": 2, "max_backoff": 2},
            "calendar": {"provider": "static", "strict": True},
        }
    )


class Phase1BProviderAndRawTest(unittest.TestCase):
    def test_source_fetch_preserves_native_columns_and_extra_fields(self):
        client = FakeAkShareClient()
        provider = AkShareEtfProvider(client=client)
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
        response = provider.fetch_source_bars(request, "510300", "none")
        self.assertEqual(response.frame.columns.tolist(), source_frame().columns.tolist())
        self.assertIn("涨跌幅", response.frame.columns)
        self.assertNotIn("raw_open", response.frame.columns)

    def test_retry_uses_bounded_exponential_backoff(self):
        sleeps = []
        client = RetryClient(failures=2)
        provider = AkShareEtfProvider(
            client=client,
            max_attempts=3,
            initial_backoff=1,
            backoff_multiplier=2,
            max_backoff=2,
            sleeper=sleeps.append,
        )
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
        response = provider.fetch_source_bars(request, "510300", "none")
        self.assertEqual(response.attempts, 3)
        self.assertEqual(sleeps, [1, 2])

    def test_non_transient_error_is_not_retried(self):
        sleeps = []
        client = RetryClient(failures=5, exception_factory=lambda: ValueError("bad parameter"))
        provider = AkShareEtfProvider(client=client, sleeper=sleeps.append)
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
        with self.assertRaises(MarketDataError):
            provider.fetch_source_bars(request, "510300", "none")
        self.assertEqual(client.calls, 1)
        self.assertEqual(sleeps, [])

    def test_transient_error_stops_at_attempt_limit(self):
        sleeps = []
        client = RetryClient(failures=10)
        provider = AkShareEtfProvider(
            client=client, max_attempts=3, initial_backoff=1, backoff_multiplier=2,
            max_backoff=2, sleeper=sleeps.append,
        )
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
        with self.assertRaises(MarketDataError):
            provider.fetch_source_bars(request, "510300", "none")
        self.assertEqual(client.calls, 3)
        self.assertEqual(sleeps, [1, 2])

    def test_raw_snapshot_is_immutable_and_rebuildable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            writer = RawSnapshotWriter(root / "raw", root / "tmp")
            request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
            response = SourceBarsResponse("510300", "none", source_frame(), 1)
            first = writer.write(response, request, "fake", "1")
            second = writer.write(response, request, "fake", "1")
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertEqual(first.frame.columns.tolist(), source_frame().columns.tolist())
            self.assertTrue((first.directory / "_SUCCESS").exists())
            (first.response_path).write_text("tampered", encoding="utf-8")
            with self.assertRaises(ValueError):
                writer.load(first.directory)


class Phase1BNormalizationAndQualityTest(unittest.TestCase):
    def test_normalizer_keeps_execution_and_research_prices_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            writer = RawSnapshotWriter(root / "raw", root / "tmp")
            request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-04")
            raw = writer.write(SourceBarsResponse("510300", "none", source_frame(base=100), 1), request, "fake", "1")
            qfq = writer.write(SourceBarsResponse("510300", "qfq", source_frame(base=10), 1), request, "fake", "1")
            raw_before = raw.frame.copy(deep=True)
            result = ETFBarNormalizer().normalize([raw, qfq], adjustment="qfq", schema_version="2.0")
            self.assertEqual(result.panel.columns.tolist(), PROCESSED_PRICE_COLUMNS)
            self.assertEqual(result.panel["raw_open"].tolist(), [100, 101])
            self.assertEqual(result.panel["adj_open"].tolist(), [10, 11])
            self.assertNotEqual(result.panel.loc[0, "raw_snapshot_id"], raw.snapshot_id)
            pd.testing.assert_frame_equal(raw.frame, raw_before)
            with self.assertRaises(ValueError):
                ETFBarNormalizer().normalize([raw], adjustment="qfq", schema_version="2.0")

    def test_calendar_ignores_weekends_and_conservatively_handles_prelisting(self):
        panel = _processed_panel(dates=("2024-01-03", "2024-01-04"))
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-07")
        calendar = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]))
        report = build_processed_quality_report(
            panel, request, dataset_id="x", schema_version="2.0", calendar_dates=calendar,
            calendar_name="static", calendar_strict=True,
        )
        self.assertEqual(report["status"], "PASS_WITH_WARNINGS")
        self.assertEqual(report["symbol_status"]["510300"]["missing_trading_dates"], [])
        self.assertTrue(any("listing date is unknown" in warning for warning in report["warnings"]))

    def test_missing_trading_day_and_unavailable_calendar_fail(self):
        panel = _processed_panel(dates=("2024-01-02", "2024-01-04"))
        request = MarketDataRequest(("510300",), "2024-01-02", "2024-01-04")
        calendar = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))
        missing = build_processed_quality_report(
            panel, request, dataset_id="x", schema_version="2.0", calendar_dates=calendar,
            calendar_name="static", calendar_strict=True,
        )
        unavailable = build_processed_quality_report(
            panel, request, dataset_id="x", schema_version="2.0", calendar_dates=None,
            calendar_name="static", calendar_error="offline", calendar_strict=True,
        )
        self.assertEqual(missing["status"], "FAILED")
        self.assertEqual(missing["symbol_status"]["510300"]["missing_trading_dates"], ["2024-01-03"])
        self.assertEqual(unavailable["status"], "FAILED")

    def test_zero_price_and_invalid_ohlc_are_errors(self):
        panel = _processed_panel(dates=("2024-01-02", "2024-01-03"))
        panel.loc[0, "raw_open"] = 0
        panel.loc[1, "adj_high"] = panel.loc[1, "adj_low"] - 1
        request = MarketDataRequest(("510300",), "2024-01-02", "2024-01-03")
        report = build_processed_quality_report(
            panel, request, dataset_id="x", schema_version="2.0",
            calendar_dates=pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03"])),
            calendar_name="static",
        )
        self.assertEqual(report["status"], "FAILED")
        self.assertEqual(report["checks"]["numeric"]["raw_open"]["non_positive"], 1)
        self.assertGreater(report["checks"]["ohlc"]["adj"]["high_below_low"], 0)


class Phase1BPipelineTest(unittest.TestCase):
    def test_pipeline_publishes_complete_dataset_with_lineage_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_config(root)
            provider = AkShareEtfProvider(client=FakeAkShareClient())
            calendar = StaticTradingCalendar(["2024-01-02", "2024-01-03"])
            first = ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run()
            calls = len(provider.client.calls)
            second = ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run()
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertEqual(len(provider.client.calls), calls)
            self.assertTrue((first.directory / "_SUCCESS").exists())
            self.assertEqual(first.manifest["execution_price_policy"], "unadjusted_next_open")
            self.assertEqual(first.manifest["resolved_config"]["retry"]["max_attempts"], 3)
            self.assertEqual(first.manifest["returned_symbols"], ["510300", "510500"])
            self.assertEqual(len(first.manifest["raw_snapshot_ids"]), 4)
            for record in first.manifest["files"]:
                self.assertEqual(len(record["sha256"]), 64)
            lineage = json.loads(first.lineage_path.read_text(encoding="utf-8"))
            self.assertEqual(len(lineage["rows"]), 2)

    def test_processed_dataset_can_be_rebuilt_from_raw_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_config(root)
            client = FakeAkShareClient()
            provider = AkShareEtfProvider(client=client)
            calendar = StaticTradingCalendar(["2024-01-02", "2024-01-03"])
            first = ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run()
            calls = len(client.calls)
            for path in sorted((root / "processed").rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            rebuilt = ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run()
            self.assertEqual(len(client.calls), calls)
            self.assertEqual(rebuilt.dataset_id, first.dataset_id)
            self.assertTrue(rebuilt.directory.exists())

    def test_failed_quality_writes_audit_report_and_does_not_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_config(root)
            provider = AkShareEtfProvider(client=FakeAkShareClient(raw_dates=("2024-01-02", "2024-01-04")))
            calendar = StaticTradingCalendar(["2024-01-02", "2024-01-03", "2024-01-04"])
            with self.assertRaises(Exception):
                ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run()
            reports = list((root / "runs").rglob("quality_report.json"))
            self.assertEqual(len(reports), 1)
            report = json.loads(reports[0].read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "FAILED")
            self.assertEqual(report["failed_stage"], "quality_gate")
            self.assertTrue(report["available_raw_snapshot_ids"])
            self.assertEqual(list((root / "processed").rglob("_SUCCESS")), [])

    def test_source_failure_reports_failed_and_not_run_symbols(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_config(root)
            provider = AkShareEtfProvider(client=RetryClient(failures=10), max_attempts=1, sleeper=lambda _: None)
            calendar = StaticTradingCalendar(["2024-01-02", "2024-01-03"])
            with self.assertRaises(MarketDataError):
                ETFDataPipeline(config, project_root=root, provider=provider, calendar=calendar).run(refresh=True)
            report_path = next((root / "runs").rglob("quality_report.json"))
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["symbol_status"]["510300"]["status"], "FAILED")
            self.assertEqual(report["symbol_status"]["510500"]["status"], "NOT_RUN")

    def test_atomic_directory_cleans_failed_temporary_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "formal"
            with self.assertRaises(RuntimeError):
                with atomic_directory(target, root / "tmp") as temporary:
                    (temporary / "partial.txt").write_text("partial", encoding="utf-8")
                    raise RuntimeError("interrupted")
            self.assertFalse(target.exists())
            self.assertEqual(list((root / "tmp").iterdir()), [])

    def test_git_state_supports_non_repo_and_dirty_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(git_state(root)["git_commit"])
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / "tracked.txt").write_text("v1", encoding="utf-8")
            subprocess.run(["git", "add", "tracked.txt"], cwd=root, check=True)
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "init"],
                cwd=root,
                check=True,
            )
            (root / "tracked.txt").write_text("v2", encoding="utf-8")
            state = git_state(root)
            self.assertIsNotNone(state["git_commit"])
            self.assertTrue(state["git_dirty"])


def _processed_panel(dates):
    rows = []
    for index, date in enumerate(dates):
        row = {
            "date": pd.Timestamp(date),
            "symbol": "510300",
            "raw_open": 100 + index,
            "raw_high": 101 + index,
            "raw_low": 99 + index,
            "raw_close": 100.5 + index,
            "adj_open": 10 + index,
            "adj_high": 11 + index,
            "adj_low": 9 + index,
            "adj_close": 10.5 + index,
            "volume": 1000,
            "amount": 10000,
            "asset_type": "ETF",
            "market": "CN",
            "source": "AKShare",
            "adjust_type": "qfq",
            "schema_version": "2.0",
            "raw_snapshot_id": "lineage",
        }
        rows.append(row)
    return pd.DataFrame(rows)[PROCESSED_PRICE_COLUMNS]


if __name__ == "__main__":
    unittest.main()
