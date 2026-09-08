import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from quant_lab.data.daily_update import IncrementalETFUpdate, UpdateBlocked, expected_trade_date, update_lock
from quant_lab.data.providers.tushare_etf import TushareETFProvider


class DailyClient:
    def __init__(self):
        self.mode = 'normal'
        self.calls = []

    def trade_cal(self, **kwargs):
        dates = pd.date_range('2023-01-01', '2023-01-15')
        return pd.DataFrame({'exchange': 'SSE', 'cal_date': dates.strftime('%Y%m%d'),
                             'is_open': [int(d.weekday() < 5 and d.day != 2) for d in dates]})

    def _dates(self, kwargs):
        self.calls.append(kwargs)
        dates = self.trade_cal()
        dates = dates.loc[(dates.is_open == 1) & dates.cal_date.between(kwargs['start_date'], kwargs['end_date']), 'cal_date'].tolist()
        if self.mode == 'timeout':
            raise TimeoutError('test timeout')
        if self.mode == 'empty':
            return []
        if self.mode == 'partial':
            return dates[:-1]
        if self.mode == 'duplicate':
            return dates + dates[:1]
        return dates

    def fund_daily(self, **kwargs):
        dates = self._dates(kwargs)
        prices = [10 + pd.Timestamp(d).day / 100 for d in dates]
        if self.mode == 'revision':
            prices = [p + 1 for p in prices]
        return pd.DataFrame({'ts_code': [kwargs['ts_code']] * len(dates), 'trade_date': dates,
            'open': prices, 'high': [p + .1 for p in prices], 'low': [p - .1 for p in prices],
            'close': prices, 'vol': [1000.] * len(dates), 'amount': [1000.] * len(dates)})

    def fund_adj(self, **kwargs):
        dates = self._dates(kwargs)
        return pd.DataFrame({'ts_code': [kwargs['ts_code']] * len(dates),
                             'trade_date': dates, 'adj_factor': [1.] * len(dates)})


class DailyUpdateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.client = DailyClient()
        self.update = IncrementalETFUpdate(self.root,
            provider=TushareETFProvider(client=self.client, sleeper=lambda _: None), overlap_sessions=2)

    def run_day(self, day=6, **kwargs):
        return self.update.run({'510300': '2012-01-01'}, '2023-01-01',
            datetime.fromisoformat(f'2023-01-{day:02d}T21:00:00+08:00'), **kwargs)

    def test_initial_and_same_day_are_idempotent(self):
        a = self.run_day()
        b = self.run_day()
        self.assertEqual(a['status'], 'SUCCESS')
        self.assertEqual(b['status'], 'SKIPPED')
        self.assertEqual(a['dataset_hash'], b['dataset_hash'])

    def test_frozen_seed_extension_rebuild_and_repeat(self):
        initial = self.run_day(6)
        seed = Path(initial['dataset_path'])
        before = (seed / 'price_panel.csv').read_bytes()
        update = IncrementalETFUpdate(self.root / 'tracking', provider=self.update.provider,
                                     overlap_sessions=2, seed_dataset=seed)
        result = update.run({'510300': '2012-01-01'}, '2023-01-01',
                            datetime.fromisoformat('2023-01-09T21:00:00+08:00'))
        self.assertEqual(result['request_start'], '2023-01-05')
        self.assertEqual(before, (seed / 'price_panel.csv').read_bytes())
        panel, digest = update.rebuild_from_raw(result['dataset_hash'][:16])
        self.assertEqual(digest, result['dataset_hash'])
        self.assertEqual(len(panel), 5)
        repeat = update.run({'510300': '2012-01-01'}, '2023-01-01',
                            datetime.fromisoformat('2023-01-09T21:00:00+08:00'))
        self.assertEqual(repeat['status'], 'SKIPPED')

    def test_incremental_one_and_multiple_days(self):
        self.run_day()
        self.client.calls.clear()
        next_day = self.run_day(9)
        self.assertEqual(next_day['request_start'], '2023-01-05')
        later = self.run_day(12)
        self.assertEqual(later['latest_local_date_after'], '2023-01-12')
        panel, _ = self.update.current()
        self.assertEqual(len(panel), 8)
        self.assertFalse(panel.duplicated(['date', 'symbol']).any())

    def test_raw_rebuild_survives_corrupted_processed_without_network(self):
        self.run_day()
        result = self.run_day(9)
        identity = result['dataset_hash'][:16]
        (self.root / 'processed' / identity / 'price_panel.csv').write_text('corrupt')
        self.client.mode = 'timeout'
        calls = len(self.client.calls)
        panel, digest = self.update.rebuild_from_raw(identity)
        self.assertEqual(digest, result['dataset_hash'])
        self.assertEqual(len(panel), 5)
        self.assertEqual(calls, len(self.client.calls))

    def test_weekend_and_holiday_and_publication_cutoff(self):
        a = self.run_day(6)
        b = self.run_day(8)
        self.assertEqual(a['dataset_hash'], b['dataset_hash'])
        cal = self.client.trade_cal()
        morning = datetime.fromisoformat('2023-01-04T09:00:00+08:00')
        self.assertEqual(str(expected_trade_date(cal, morning, '2023-01-01').date()), '2023-01-03')
        with self.assertRaises(UpdateBlocked):
            expected_trade_date(cal, datetime.fromisoformat('2023-01-02T21:00:00+08:00'), '2023-01-01')

    def test_stale_calendar_is_not_accepted_as_current(self):
        cal = self.client.trade_cal().iloc[:3]
        with self.assertRaisesRegex(UpdateBlocked, 'CALENDAR_INCOMPLETE'):
            self.run_day(6, calendar=cal)

    def test_api_faults_keep_previous_pointer(self):
        self.run_day()
        before = (self.root / 'latest.json').read_bytes()
        for mode in ('empty', 'partial', 'duplicate', 'timeout', 'revision'):
            with self.subTest(mode=mode):
                self.client.mode = mode
                with self.assertRaises(Exception):
                    self.run_day(9)
                self.assertEqual(before, (self.root / 'latest.json').read_bytes())
                self.assertFalse((self.root / 'update.lock').exists())

    def test_failed_publish_keeps_previous_pointer(self):
        self.run_day()
        before = (self.root / 'latest.json').read_bytes()
        from quant_lab.data import daily_update
        original = daily_update.write_json
        def fail_pointer(path, value):
            if Path(path).name == 'latest.json':
                raise OSError('injected disk failure')
            return original(path, value)
        with patch.object(daily_update, 'write_json', side_effect=fail_pointer):
            with self.assertRaises(OSError):
                self.run_day(9)
        self.assertEqual(before, (self.root / 'latest.json').read_bytes())
        self.assertEqual(self.run_day(9)['status'], 'SUCCESS')

    def test_corrupted_local_data_blocks_before_network(self):
        self.run_day()
        identity = json.loads((self.root / 'latest.json').read_text())['dataset_id']
        (self.root / 'processed' / identity / 'price_panel.csv').write_text('corrupt')
        count = len(self.client.calls)
        with self.assertRaises(ValueError):
            self.run_day(9)
        self.assertEqual(count, len(self.client.calls))

    def test_lock_and_dry_run(self):
        with update_lock(self.root):
            with self.assertRaisesRegex(UpdateBlocked, 'CONCURRENT'):
                self.run_day()
        result = self.run_day(dry_run=True, calendar=self.client.trade_cal())
        self.assertEqual(result['reason'], 'DRY_RUN')
        self.assertEqual(len(self.client.calls), 0)
        self.assertFalse((self.root / 'latest.json').exists())

    def test_orchestration_logs_failure_without_sensitive_error_text(self):
        from quant_lab.daily import run_daily
        config = {'store_root': 'data/daily/test', 'symbols': {'510300': '2012-05-28'}, 'start_date': '2023-01-01'}
        now = datetime.fromisoformat('2023-01-06T21:00:00+08:00')
        kwargs = dict(project_root=self.root, as_of=now, calendar=self.client.trade_cal(),
                      provider=self.update.provider, dry_run=False)
        report, code = run_daily(config, **kwargs)
        self.assertEqual(code, 0)
        self.assertEqual(report['status'], 'WARNING')
        self.assertEqual(report['strategy_status'], 'NOT_RUN_HOLDOUT_LOCKED')
        last_good = (self.root / 'outputs/daily/last_data_success.json').read_bytes()
        self.client.mode = 'timeout'
        report, code = run_daily(config, **kwargs)
        self.assertEqual(code, 1)
        self.assertEqual(report['status'], 'FAILED')
        self.assertEqual(last_good, (self.root / 'outputs/daily/last_data_success.json').read_bytes())



if __name__ == '__main__':
    unittest.main()
