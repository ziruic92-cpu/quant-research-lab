import tempfile
import unittest
import json
from pathlib import Path

import pandas as pd

from quant_lab.data.providers import AkShareEtfProvider, MarketDataProvider, MarketDataRequest
from quant_lab.data.snapshots import fetch_price_snapshot


class FakeAkShareClient:
    __version__ = "test"

    def fund_etf_hist_em(self, **kwargs):
        return pd.DataFrame(
            {
                "日期": ["2024-01-02", "2024-01-03"],
                "开盘": [3.50, 3.55],
                "收盘": [3.54, 3.52],
                "最高": [3.56, 3.58],
                "最低": [3.48, 3.50],
                "成交量": [1000, 1200],
                "成交额": [3520.0, 4250.0],
            }
        )


class CountingProvider(MarketDataProvider):
    name = "counting_test"

    def __init__(self):
        self.calls = 0

    @property
    def version(self):
        return "1"

    def fetch_bars(self, request):
        self.calls += 1
        rows = []
        for symbol in request.symbols:
            rows.extend(
                [
                    {
                        "date": pd.Timestamp("2024-01-02"),
                        "symbol": symbol,
                        "open": 10.0,
                        "high": 10.5,
                        "low": 9.8,
                        "close": 10.2,
                        "adj_close": 10.2,
                        "volume": 1000,
                        "amount": 10200.0,
                    },
                    {
                        "date": pd.Timestamp("2024-01-03"),
                        "symbol": symbol,
                        "open": 10.2,
                        "high": 10.6,
                        "low": 10.0,
                        "close": 10.4,
                        "adj_close": 10.4,
                        "volume": 1100,
                        "amount": 11440.0,
                    },
                ]
            )
        return pd.DataFrame(rows)


class DataProviderTest(unittest.TestCase):
    def test_request_normalizes_dates_and_rejects_duplicate_symbols(self):
        request = MarketDataRequest(symbols=("510300",), start_date="20240101", end_date="2024-01-31")
        self.assertEqual(request.start_date, "2024-01-01")
        with self.assertRaises(ValueError):
            MarketDataRequest(symbols=("510300", "510300"), start_date="2024-01-01", end_date="2024-01-31")

    def test_akshare_response_is_normalized_to_price_panel(self):
        provider = AkShareEtfProvider(client=FakeAkShareClient())
        request = MarketDataRequest(symbols=("510300",), start_date="2024-01-01", end_date="2024-01-31")
        panel = provider.fetch_bars(request)
        self.assertEqual(panel["symbol"].unique().tolist(), ["510300"])
        self.assertEqual(panel["adj_close"].tolist(), panel["close"].tolist())
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(panel["date"]))

    def test_snapshot_cache_avoids_repeated_provider_calls(self):
        provider = CountingProvider()
        request = MarketDataRequest(
            symbols=("510300", "510500"),
            start_date="2024-01-01",
            end_date="2024-01-31",
        )
        with tempfile.TemporaryDirectory() as tmp:
            first = fetch_price_snapshot(provider, request, raw_root=Path(tmp))
            second = fetch_price_snapshot(provider, request, raw_root=Path(tmp))
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertEqual(provider.calls, 1)
            self.assertEqual(second.quality["rows"], 4)
            self.assertTrue(second.panel_path.exists())
            self.assertTrue(second.manifest_path.exists())
            self.assertTrue(second.quality_path.exists())
            self.assertEqual(second.snapshot_id, second.manifest["panel_sha256"][:16])

    def test_refresh_fetches_again(self):
        provider = CountingProvider()
        request = MarketDataRequest(symbols=("510300",), start_date="2024-01-01", end_date="2024-01-31")
        with tempfile.TemporaryDirectory() as tmp:
            fetch_price_snapshot(provider, request, raw_root=Path(tmp))
            fetch_price_snapshot(provider, request, raw_root=Path(tmp), refresh=True)
            self.assertEqual(provider.calls, 2)

    def test_legacy_request_cache_is_migrated_without_network_call(self):
        provider = CountingProvider()
        request = MarketDataRequest(symbols=("510300",), start_date="2024-01-01", end_date="2024-01-31")
        with tempfile.TemporaryDirectory() as tmp:
            first = fetch_price_snapshot(provider, request, raw_root=Path(tmp))
            request_directory = first.directory.parent
            legacy_files = {
                "price_panel.csv": first.panel_path.read_bytes(),
                "manifest.json": first.manifest_path.read_bytes(),
                "quality.json": first.quality_path.read_bytes(),
            }
            for child in request_directory.iterdir():
                if child.is_dir():
                    for path in child.iterdir():
                        path.unlink()
                    child.rmdir()
                else:
                    child.unlink()
            for name, content in legacy_files.items():
                (request_directory / name).write_bytes(content)

            provider.calls = 0
            migrated = fetch_price_snapshot(provider, request, raw_root=Path(tmp))
            self.assertTrue(migrated.cache_hit)
            self.assertEqual(provider.calls, 0)
            latest = json.loads((request_directory / "latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest["snapshot_id"], migrated.snapshot_id)


if __name__ == "__main__":
    unittest.main()
