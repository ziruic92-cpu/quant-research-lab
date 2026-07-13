from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from quant_lab.data.primary_config import PrimaryDataConfig
from quant_lab.data.primary_pipeline import TusharePrimaryPipeline
from quant_lab.data.providers import MarketDataRequest
from quant_lab.data.providers.tushare_etf import MissingCredentialError, TushareETFProvider, TushareSourceResponse
from quant_lab.data.symbols import SymbolMapper, SymbolMappingError
from quant_lab.data.tdx_validator import TdxQuantETFValidator, TdxValidationConfig, deterministic_sample_dates
from quant_lab.data.tushare_normalization import TushareETFNormalizer


class FakeTushare:
    def __init__(self): self.calls = []
    def fund_daily(self, **kwargs):
        self.calls.append(("fund_daily", kwargs))
        return pd.DataFrame({"ts_code":[kwargs["ts_code"]]*2,"trade_date":["20240103","20240102"],
            "pre_close":[100,99],"open":[101,100],"high":[102,101],"low":[100,99],"close":[101.5,100.5],
            "change":[1,1],"pct_chg":[1,1],"vol":[10,20],"amount":[100,200]})
    def fund_adj(self, **kwargs):
        self.calls.append(("fund_adj", kwargs))
        return pd.DataFrame({"ts_code":[kwargs["ts_code"]]*2,"trade_date":["20240103","20240102"],"adj_factor":[2.0,1.0]})
    def trade_cal(self, **kwargs):
        self.calls.append(("trade_cal", kwargs))
        return pd.DataFrame({"exchange":["SSE"]*3,"cal_date":["20240101","20240102","20240103"],
                             "is_open":[0,1,1],"pretrade_date":["20231229","20231229","20240102"]})


def config(root: Path, tolerances=True):
    return PrimaryDataConfig(
        "test", ("510300","510500"), "2024-01-01", "2024-01-03", "tushare", "tdxquant",
        ("akshare_eastmoney",), "TUSHARE_TOKEN", 2, 1e-9 if tolerances else None,
        1e-9 if tolerances else None, "provider_native", str(root/"raw"), str(root/"processed"),
        str(root/"runs"), str(root/"tmp"), "3.0")


class FakeTdx:
    def fetch(self, symbol, kind):
        if kind == "none":
            return pd.DataFrame({"date":["2024-01-02","2024-01-03"],"open":[100,101],"high":[101,102],
                                 "low":[99,100],"close":[100.5,101.5]})
        return pd.DataFrame({"date":["2024-01-02","2024-01-03"],"open":[50,101],"high":[50.5,102],
                             "low":[49.5,100],"close":[50.25,101.5]})


class FailingOptional:
    def fetch_source_bars(self, *args, **kwargs): raise ConnectionError("offline")


class TushareSourceTest(unittest.TestCase):
    def test_symbol_mapping(self):
        self.assertEqual(SymbolMapper.to_tushare("510300"), "510300.SH")
        self.assertEqual(SymbolMapper.to_tushare("510500"), "510500.SH")
        self.assertEqual(SymbolMapper.from_tushare("510300.SH"), "510300")
        with self.assertRaises(SymbolMappingError): SymbolMapper.to_tushare("ABC")

    def test_missing_token_fails_before_client_creation(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MissingCredentialError): _ = TushareETFProvider().client

    def test_source_calls_and_native_columns(self):
        client = FakeTushare(); provider = TushareETFProvider(client=client)
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-03")
        daily = provider.fetch_source(request, "510300", "fund_daily")
        adj = provider.fetch_source(request, "510300", "fund_adj")
        self.assertEqual(client.calls[0][1]["ts_code"], "510300.SH")
        self.assertIn("vol", daily.frame.columns); self.assertNotIn("raw_open", daily.frame.columns)
        self.assertEqual(adj.frame.columns.tolist(), ["ts_code","trade_date","adj_factor"])

    def test_adjustment_formula_anchor_and_units(self):
        request = MarketDataRequest(("510300",), "2024-01-01", "2024-01-03")
        client = FakeTushare(); provider = TushareETFProvider(client=client)
        d = provider.fetch_source(request,"510300","fund_daily"); a = provider.fetch_source(request,"510300","fund_adj")
        daily = type("S",(),{"frame":d.frame,"symbol":"510300.SH","snapshot_id":"d"})()
        adj = type("S",(),{"frame":a.frame,"symbol":"510300.SH","snapshot_id":"a"})()
        result = TushareETFNormalizer().normalize_symbol(daily, adj, "3.0")
        self.assertEqual(result.anchor_date, "2024-01-03"); self.assertEqual(result.anchor_factor, 2.0)
        self.assertEqual(result.panel["normalized_adj_factor"].tolist(), [0.5,1.0])
        self.assertEqual(result.panel["adj_open"].tolist(), [50.0,101.0])
        self.assertEqual(result.panel["volume"].tolist(), [2000.0,1000.0])
        self.assertEqual(result.panel["amount"].tolist(), [200000.0,100000.0])

    def test_missing_factor_date_is_rejected(self):
        client=FakeTushare(); request=MarketDataRequest(("510300",),"2024-01-01","2024-01-03")
        d=TushareETFProvider(client=client).fetch_source(request,"510300","fund_daily")
        daily=type("S",(),{"frame":d.frame,"symbol":"510300.SH","snapshot_id":"d"})()
        adj=type("S",(),{"frame":client.fund_adj(ts_code="510300.SH")[:1],"symbol":"510300.SH","snapshot_id":"a"})()
        with self.assertRaises(ValueError): TushareETFNormalizer().normalize_symbol(daily,adj,"3.0")


class ValidatorAndPipelineTest(unittest.TestCase):
    def test_tdx_deterministic_and_tolerance(self):
        panel = _primary_panel("510300")
        dates1 = deterministic_sample_dates(panel, 2); dates2 = deterministic_sample_dates(panel, 2)
        self.assertEqual(dates1, dates2)
        good = TdxQuantETFValidator(TdxValidationConfig(2,1e-9,1e-9,"native"), FakeTdx()).validate(panel)
        bad_client = FakeTdx(); bad_client.fetch = lambda s,k: FakeTdx().fetch(s,k).assign(close=999)
        bad = TdxQuantETFValidator(TdxValidationConfig(2,1e-9,1e-9,"native"), bad_client).validate(panel)
        self.assertEqual(good["status"], "PASS"); self.assertEqual(bad["status"], "FAILED")

    def test_not_available_is_not_pass(self):
        result = TdxQuantETFValidator(TdxValidationConfig(2,None,None,"native")).validate(_primary_panel("510300"))
        self.assertEqual(result["status"], "NOT_AVAILABLE")

    def test_tdx_missing_date_is_failed(self):
        client=FakeTdx(); original=client.fetch
        client.fetch=lambda s,k: original(s,k).iloc[:1]
        result=TdxQuantETFValidator(TdxValidationConfig(2,1e-9,1e-9,"native"),client).validate(_primary_panel("510300"))
        self.assertEqual(result["status"],"FAILED")

    def test_online_publish_optional_failure_and_offline_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); client=FakeTushare(); provider=TushareETFProvider(client=client)
            validator=TdxQuantETFValidator(TdxValidationConfig(2,1e-9,1e-9,"native"),FakeTdx())
            pipe=TusharePrimaryPipeline(config(root),project_root=root,provider=provider,validator=validator,
                                        optional_checker=FailingOptional())
            online=pipe.run(refresh=True)
            self.assertTrue((online.directory/"_SUCCESS").exists())
            report=json.loads(online.run_report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["phase1b_gate"],"PASSED")
            self.assertEqual(report["provider_status"]["eastmoney_optional"],"FAILED")
            self.assertNotIn("token", json.dumps(online.manifest).lower())
            calls=len(client.calls); shutil.rmtree(root/"processed")
            rebuilt=pipe.run(offline=True,force_rebuild=True)
            self.assertEqual(len(client.calls),calls)
            self.assertEqual(online.content_hash,rebuilt.content_hash)
            self.assertEqual(rebuilt.cache_type,"RAW_REBUILD")


def _primary_panel(symbol):
    rows=[]
    for date, raw, factor in [("2024-01-02",100,0.5),("2024-01-03",101,1.0)]:
        rows.append({"date":pd.Timestamp(date),"symbol":symbol,"raw_open":raw,"raw_high":raw+1,"raw_low":raw-1,
                     "raw_close":raw+0.5,"adj_open":raw*factor,"adj_high":(raw+1)*factor,
                     "adj_low":(raw-1)*factor,"adj_close":(raw+0.5)*factor})
    return pd.DataFrame(rows)


if __name__ == "__main__": unittest.main()
