from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from quant_lab.data.providers import MarketDataRequest
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.source_store import SourceSnapshotStore
from quant_lab.data.tushare_normalization import ResearchDateAlignmentError, TushareETFNormalizer


def daily_frame(dates):
    return pd.DataFrame(
        {"ts_code": ["510300.SH"] * len(dates), "trade_date": dates,
         "open": [10.0] * len(dates), "high": [11.0] * len(dates),
         "low": [9.0] * len(dates), "close": [10.5] * len(dates),
         "vol": [100.0] * len(dates), "amount": [1000.0] * len(dates)}
    )


def sources(daily_dates, adj_dates, factors):
    daily = SimpleNamespace(
        frame=daily_frame(daily_dates), symbol="510300.SH", snapshot_id="daily",
        directory=Path("daily"), metadata={"start_date": "2024-01-01", "end_date": "2024-01-05"},
    )
    adj = SimpleNamespace(
        frame=pd.DataFrame({"ts_code": ["510300.SH"] * len(adj_dates), "trade_date": adj_dates, "adj_factor": factors}),
        symbol="510300.SH", snapshot_id="adj", directory=Path("adj"),
        metadata={"start_date": "2024-01-01", "end_date": "2024-01-05"},
    )
    return daily, adj


class ChunkClient:
    def __init__(self):
        self.calls = []
        self.dates = ["20231229", "20240102", "20240103"]

    def _dates(self, kwargs):
        return [date for date in self.dates if kwargs["start_date"] <= date <= kwargs["end_date"]]

    def fund_daily(self, **kwargs):
        self.calls.append(("fund_daily", kwargs))
        return daily_frame(self._dates(kwargs))

    def fund_adj(self, **kwargs):
        self.calls.append(("fund_adj", kwargs))
        dates = self._dates(kwargs)
        return pd.DataFrame({"ts_code": [kwargs["ts_code"]] * len(dates), "trade_date": dates, "adj_factor": [1.0] * len(dates)})


class ResearchAlignmentTest(unittest.TestCase):
    def normalize(self, daily, adj, verified=(), controlled=True):
        return TushareETFNormalizer().normalize_symbol_research(
            daily, adj, "research", verified_orphan_dates=set(verified),
            allow_controlled_factor_fill=controlled,
        )

    def test_dates_exactly_match(self):
        daily, adj = sources(["20240102", "20240103"], ["20240102", "20240103"], [1.0, 1.0])
        result = self.normalize(daily, adj)
        self.assertEqual(len(result.panel), 2)
        self.assertEqual(result.alignment_audit["left_only_dates"], [])
        self.assertEqual(result.alignment_audit["right_only_dates"], [])

    def test_verified_orphan_adjustment_does_not_create_price_row(self):
        daily, adj = sources(["20240102", "20240104"], ["20240102", "20240103", "20240104"], [1.0, 1.0, 1.0])
        result = self.normalize(daily, adj, {"510300.SH:2024-01-03"})
        self.assertEqual(len(result.panel), 2)
        self.assertEqual(len(result.alignment_audit["verified_orphan_adjustments"]), 1)
        self.assertNotIn(pd.Timestamp("2024-01-03"), set(result.panel["date"]))

    def test_unverified_orphan_fails(self):
        daily, adj = sources(["20240102", "20240104"], ["20240102", "20240103", "20240104"], [1.0, 1.0, 1.0])
        with self.assertRaises(ResearchDateAlignmentError):
            self.normalize(daily, adj)

    def test_orphan_with_unrecognized_factor_transition_fails(self):
        daily, adj = sources(["20240102", "20240104"], ["20240102", "20240103", "20240104"], [1.0, 2.0, 3.0])
        with self.assertRaises(ResearchDateAlignmentError):
            self.normalize(daily, adj, {"510300.SH:2024-01-03"})

    def test_left_only_fails_by_default(self):
        daily, adj = sources(["20240102", "20240103", "20240104"], ["20240102", "20240104"], [1.0, 1.0])
        with self.assertRaises(ResearchDateAlignmentError):
            self.normalize(daily, adj, controlled=False)

    def test_equal_bounding_factors_allow_controlled_fill(self):
        daily, adj = sources(["20240102", "20240103", "20240104"], ["20240102", "20240104"], [1.0, 1.0])
        result = self.normalize(daily, adj)
        self.assertEqual(result.panel["adj_factor"].tolist(), [1.0, 1.0, 1.0])
        self.assertEqual(result.alignment_audit["controlled_factor_fills"][0]["fill_method"], "bounded_equal_factor")

    def test_unequal_bounding_factors_forbid_fill(self):
        daily, adj = sources(["20240102", "20240103", "20240104"], ["20240102", "20240104"], [1.0, 2.0])
        with self.assertRaises(ResearchDateAlignmentError):
            self.normalize(daily, adj)

    def test_chunk_boundaries_are_non_overlapping_and_complete(self):
        client = ChunkClient()
        provider = TushareETFProvider(client=client, limit_warning_thresholds={"fund_daily": 1, "fund_adj": 1})
        request = MarketDataRequest(("510300",), "2023-12-29", "2024-01-03")
        response = provider.fetch_source_chunked(request, "510300", "fund_daily", chunk_years=1)
        self.assertEqual(response.frame["trade_date"].astype(str).tolist(), ["20240103", "20240102", "20231229"])
        self.assertEqual(len(response.segments), 2)
        self.assertEqual(response.segments[0]["end_date"], "2023-12-31")
        self.assertEqual(response.segments[1]["start_date"], "2024-01-01")
        self.assertTrue(all(segment["limit_warning"] for segment in response.segments))

    def test_chunk_metadata_is_preserved_in_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = ChunkClient()
            provider = TushareETFProvider(client=client)
            request = MarketDataRequest(("510300",), "2023-12-29", "2024-01-03")
            response = provider.fetch_source_chunked(request, "510300", "fund_daily")
            snapshot = SourceSnapshotStore(root / "raw", root / "tmp").write(response, request, "tushare", "test")
            self.assertTrue(snapshot.metadata["chunked_request"])
            self.assertEqual(len(snapshot.metadata["request_segments"]), 2)
            loaded = SourceSnapshotStore.load(snapshot.directory)
            self.assertEqual(loaded.snapshot_id, snapshot.snapshot_id)

    def test_phase1b_frozen_dataset_identity_is_unchanged(self):
        root = Path(__file__).resolve().parents[1]
        manifest = root / "data/processed/etf_daily/request=4bf1e0b7ace8339a/dataset=791e013f517c3f0b/manifest.json"
        value = __import__("json").loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(value["dataset_id"], "791e013f517c3f0b")
        self.assertEqual(value["content_hash"], "791e013f517c3f0b05a6af5d4e69a1008f8eb339d5a03266702badd6525a56c5")


if __name__ == "__main__":
    unittest.main()
