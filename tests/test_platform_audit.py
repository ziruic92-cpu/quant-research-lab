import tempfile
import unittest
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.fill import Fill
from quant_lab.backtest.order import OrderSide
from quant_lab.backtest.portfolio import Portfolio
from quant_lab.backtest.position import Position
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.providers.base import MarketDataError
from quant_lab.research.strategy_diagnostics import annual_path_metrics, comparative_path_metrics


class PlatformRegressionTest(unittest.TestCase):
    def test_reference_recalculates_dividend_instead_of_trusting_event_log(self):
        from quant_lab.audit.reference_ledger import replay_reference_ledger
        panel = pd.DataFrame({'date': pd.bdate_range('2023-01-02', periods=4),
                              'symbol': 'AAA', 'raw_close': [10., 10., 9., 9.]})
        fills = pd.DataFrame([{'date': '2023-01-02', 'symbol': 'AAA', 'quantity': 10,
                              'price': 10., 'side': 'BUY', 'trade_id': 'T', 'commission': 0.}])
        event = {'event_id': 'D', 'symbol': 'AAA', 'event_type': 'CASH_DISTRIBUTION',
                 'record_date': '2023-01-03', 'ex_date': '2023-01-04', 'pay_date': '2023-01-05',
                 'cash_per_share': 1., 'verification_status': 'VERIFIED'}
        bad_log = pd.DataFrame([{'date': '2023-01-04', 'symbol': 'AAA', 'step': 'EX',
                                'event_id': 'D', 'cash_amount': 999.}])
        result = replay_reference_ledger(100., fills, bad_log, panel, event_book=[event])
        self.assertAlmostEqual(result.history.iloc[-1]['cash'], 10.)
        self.assertAlmostEqual(result.history.iloc[-1]['nav'], 1.)

    def test_first_month_is_included_in_monthly_win_rate(self):
        from quant_lab.audit.metrics import audited_metrics
        h = pd.DataFrame({'date': pd.to_datetime(['2023-01-03', '2023-01-31', '2023-02-28']),
                          'daily_return': [0., .1, -.1], 'nav': [1., 1.1, .99], 'total_asset': [100., 110., 99.]})
        self.assertAlmostEqual(audited_metrics(h, pd.DataFrame(), h, h)['monthly_win_rate'], .5)

    def test_nan_costs_are_rejected(self):
        from quant_lab.backtest.costs import CostSchedule
        with self.assertRaises(ValueError):
            CostSchedule(commission_rate=np.nan)

    def test_invalid_event_dates_are_rejected(self):
        from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType
        with self.assertRaises(ValueError):
            CorporateActionEvent('bad', 'AAA', CorporateActionType.CASH_DISTRIBUTION,
                record_date=date(2023, 1, 5), ex_date=date(2023, 1, 4), pay_date=date(2023, 1, 6),
                cash_per_share=1, verification_status='VERIFIED')

    def test_file_corruption_and_missing_success_are_blocked(self):
        from quant_lab.data.reliability import verify_manifest_files, sha256_file
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'panel.csv'
            path.write_text('original', encoding='utf-8')
            manifest = {'files': [{'path': 'panel.csv', 'sha256': sha256_file(path)}]}
            with self.assertRaises(ValueError):
                verify_manifest_files(root, manifest)
            (root / '_SUCCESS').touch()
            verify_manifest_files(root, manifest)
            path.write_text('corrupted', encoding='utf-8')
            with self.assertRaises(ValueError):
                verify_manifest_files(root, manifest)

    def test_static_scan_keyword_forms(self):
        from quant_lab.audit.lookahead import scan_source
        code = "x.shift(periods=-1)\nx.fillna(method='bfill')\nx.rolling(3, center=True)\npd.merge_asof(a,b,direction='forward')"
        self.assertEqual({r['rule'] for r in scan_source(code)},
                         {'NEGATIVE_SHIFT', 'BACKWARD_FILL', 'CENTERED_WINDOW', 'FUTURE_ASOF'})

    def test_failed_sale_is_atomic_including_realized_pnl(self):
        p = Portfolio(0)
        p.positions['AAA'] = Position('AAA', 1, 10, 10)
        fill = Fill('T', 'AAA', date(2023, 1, 3), OrderSide.SELL, 10, 1, 20, 0, 10)
        with self.assertRaises(ValueError):
            p.apply_fill(fill)
        self.assertEqual(p.realized_pnl, 0)
        self.assertEqual(p.cash, 0)
        self.assertEqual(p.shares('AAA'), 1)

    def test_same_engine_repeated_run_has_identical_orders(self):
        panel = pd.DataFrame({'date': pd.bdate_range('2023-01-02', periods=3),
                              'symbol': 'AAA', 'raw_open': 10., 'raw_close': 10.})
        signal = Signal(date(2023, 1, 2), 'AAA', .5, SignalAction.BUY)
        engine = AccountBacktestEngine(AccountBacktestConfig(1000, 0, 0, 'AAA', 't_plus_1_raw_open'))
        a = engine.run(panel, [signal])
        b = engine.run(panel, [signal])
        pd.testing.assert_frame_equal(a.orders, b.orders)

    def test_engine_rejects_infinite_close(self):
        panel = pd.DataFrame({'date': ['2023-01-02'], 'symbol': ['AAA'],
                              'raw_open': [10.], 'raw_close': [np.inf]})
        with self.assertRaises(ValueError):
            AccountBacktestEngine(AccountBacktestConfig(1000, 0, 0, 'AAA', 't_plus_1_raw_open')).run(panel, [])

    def test_window_drawdown_includes_opening_wealth(self):
        h = pd.DataFrame({'date': pd.to_datetime(['2023-01-03', '2023-01-04']),
                          'daily_return': [-.1, 0.], 'nav': [.9, .9]})
        self.assertAlmostEqual(annual_path_metrics(h).iloc[0].maximum_drawdown, -.1)

    def test_benchmark_extra_dates_fail_alignment(self):
        h = pd.DataFrame({'date': pd.bdate_range('2023-01-02', periods=3),
                          'daily_return': [0., 0., 0.], 'nav': 1.})
        with self.assertRaises(ValueError):
            comparative_path_metrics(h.iloc[:2], h)

    def test_provider_rejects_wrong_symbol(self):
        f = pd.DataFrame({'ts_code': ['510500.SH'], 'trade_date': ['20230103'], 'adj_factor': [1.]})
        with self.assertRaises(MarketDataError):
            TushareETFProvider._validate_source(f, 'fund_adj', '510300.SH')


if __name__ == '__main__':
    unittest.main()
