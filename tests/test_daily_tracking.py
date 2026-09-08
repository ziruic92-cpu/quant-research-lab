import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from quant_lab.daily import run_daily
from quant_lab.research.daily_tracking import run_tracking


class DailyTrackingTest(unittest.TestCase):
    def test_cash_evidence_cannot_cover_a_split(self):
        from quant_lab.data.daily_events import cash_event
        import pandas as pd
        row = {'ts_code': '510500.SH', 'div_proc': '实施', 'ann_date': '20260708',
            'record_date': '20260714', 'ex_date': '20260715', 'pay_date': '20260720', 'div_cash': .149}
        event = cash_event(row, '510500', pd.Timestamp('2026-07-15'), 8.413, .3341, .3401, 'hash')
        self.assertEqual(event.cash_per_share, .149)
        with self.assertRaisesRegex(ValueError, 'NOT_EXPLAINED_BY_CASH'):
            cash_event(row, '510500', pd.Timestamp('2026-07-15'), 8.413, .3341, .6682, 'hash')
        with self.assertRaisesRegex(ValueError, 'IDENTITY_OR_STATUS_INVALID'):
            cash_event({**row, 'div_proc': '预案'}, '510500', pd.Timestamp('2026-07-15'), 8.413, .3341, .3401, 'hash')

    def test_unauthorized_tracking_is_rejected_before_reading_data(self):
        with self.assertRaisesRegex(ValueError, 'authorization'):
            run_tracking(Path('.'), Path('missing'), {})

    def test_data_success_calls_tracking_with_published_dataset(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = {'store_root': 'data/daily/test', 'symbols': {}, 'start_date': '2018-01-01',
                      'tracking': {'authorization': 'FIXED_PARAMETERS_LATEST_DATA'}}
            update = {'status': 'SUCCESS', 'dataset_path': str(root / 'published'),
                      'dataset_hash': 'new_hash', 'expected_trade_date': '2026-09-04'}
            with patch('quant_lab.daily.IncrementalETFUpdate') as updater, patch(
                    'quant_lab.research.daily_tracking.run_tracking') as tracking:
                updater.return_value.run.return_value = update
                tracking.return_value = {'status': 'SUCCESS', 'output_dir': str(root / 'tracking')}
                report, code = run_daily(config, project_root=root,
                    as_of=datetime.fromisoformat('2026-09-06T21:00:00+08:00'), dry_run=False)
                self.assertEqual(code, 0)
                self.assertEqual(report['status'], 'SUCCESS')
                self.assertEqual(tracking.call_args.args[1], root / 'published')
                self.assertTrue((root / 'outputs/daily_tracking/latest.json').exists())

    def test_data_failure_does_not_run_tracking(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = {'store_root': 'data/daily/test', 'symbols': {}, 'start_date': '2018-01-01',
                      'tracking': {'authorization': 'FIXED_PARAMETERS_LATEST_DATA'}}
            with patch('quant_lab.daily.IncrementalETFUpdate') as updater, patch(
                    'quant_lab.research.daily_tracking.run_tracking') as tracking:
                updater.return_value.run.side_effect = ValueError('bad data')
                report, code = run_daily(config, project_root=root,
                    as_of=datetime.fromisoformat('2026-09-06T21:00:00+08:00'), dry_run=False)
                self.assertEqual(code, 1)
                tracking.assert_not_called()

    def test_tracking_failure_preserves_previous_success_pointer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pointer = root / 'outputs/daily_tracking/latest.json'
            pointer.parent.mkdir(parents=True)
            pointer.write_text('{"output_dir":"old"}')
            config = {'store_root': 'data/daily/test', 'symbols': {}, 'start_date': '2018-01-01',
                      'tracking': {'authorization': 'FIXED_PARAMETERS_LATEST_DATA'}}
            with patch('quant_lab.daily.IncrementalETFUpdate') as updater, patch(
                    'quant_lab.research.daily_tracking.run_tracking', side_effect=ValueError('event missing')):
                updater.return_value.run.return_value = {'status': 'SUCCESS', 'dataset_path': str(root / 'data'),
                    'dataset_hash': 'new', 'expected_trade_date': '2026-09-04'}
                report, code = run_daily(config, project_root=root,
                    as_of=datetime.fromisoformat('2026-09-06T21:00:00+08:00'), dry_run=False)
                self.assertEqual(code, 1)
                self.assertEqual(report['strategy_status'], 'FAILED')
                self.assertEqual(json.loads(pointer.read_text())['output_dir'], 'old')
