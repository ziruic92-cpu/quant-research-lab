import unittest

import pandas as pd

from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction


class Phase4AAccountingTest(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2023-01-02", periods=6)

    def config(self, **overrides):
        values = dict(
            initial_cash=1000.0,
            commission_rate=0.0,
            slippage_bps=0.0,
            benchmark="AAA",
            execution_rule="t_plus_1_raw_open",
            apply_corporate_actions=True,
        )
        values.update(overrides)
        return AccountBacktestConfig(**values)

    def panel(self, prices=None, factors=None):
        prices = prices or [10.0] * len(self.dates)
        factors = factors or [1.0] * len(self.dates)
        return pd.DataFrame({
            "date": self.dates,
            "symbol": ["AAA"] * len(self.dates),
            "raw_open": prices,
            "raw_close": prices,
            "adj_factor": factors,
            "volume": [10_000] * len(self.dates),
        })

    @staticmethod
    def split_event(dates, ratio=2.0, event_id="SPLIT"):
        return CorporateActionEvent(
            event_id, "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[2].date(), share_ratio=ratio, rounding_rule="EXACT",
            source="TEST", source_hash="split-hash", verification_status="VERIFIED",
            factor_observation_date=dates[2].date(),
        )

    @staticmethod
    def cash_event(dates, event_id="DIV"):
        return CorporateActionEvent(
            event_id, "AAA", CorporateActionType.CASH_DISTRIBUTION,
            record_date=dates[1].date(), ex_date=dates[2].date(), pay_date=dates[4].date(),
            cash_per_share=1.0, source="TEST", source_hash="cash-hash",
            verification_status="VERIFIED", factor_observation_date=dates[2].date(),
        )

    def test_verified_event_book_is_required(self):
        with self.assertRaisesRegex(ValueError, "event book is required"):
            AccountBacktestEngine(self.config()).run(self.panel(), [])

    def test_unclassified_factor_change_blocks_run(self):
        panel = self.panel(factors=[1, 1, 2, 2, 2, 2])
        with self.assertRaisesRegex(ValueError, "unclassified adj_factor changes"):
            AccountBacktestEngine(self.config()).run(panel, [], [])

    def test_split_preserves_economic_value(self):
        panel = self.panel(
            prices=[10, 10, 5, 5, 5, 5], factors=[1, 1, 2, 2, 2, 2]
        )
        signal = Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY)
        result = AccountBacktestEngine(self.config()).run(
            panel, [signal], [self.split_event(self.dates)]
        )
        self.assertEqual(result.positions_daily.query("date == @self.dates[2]").iloc[0].shares, 200)
        self.assertAlmostEqual(result.portfolio_history.iloc[2].nav, 1.0)

    def test_share_event_waits_for_verified_factor_observation_date(self):
        panel = self.panel(
            prices=[10, 10, 10, 5, 5, 5], factors=[1, 1, 1, 2, 2, 2]
        )
        event = CorporateActionEvent(
            "DELAYED-SPLIT", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=self.dates[2].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="delayed-split", verification_status="VERIFIED",
            factor_observation_date=self.dates[3].date(),
        )
        result = AccountBacktestEngine(self.config()).run(
            panel,
            [Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY)],
            [event],
        )
        effective_day_position = result.positions_daily.query(
            "date == @self.dates[2]"
        ).iloc[0]
        observation_day_position = result.positions_daily.query(
            "date == @self.dates[3]"
        ).iloc[0]
        self.assertEqual(effective_day_position.shares, 100)
        self.assertEqual(observation_day_position.shares, 200)
        self.assertAlmostEqual(result.portfolio_history.iloc[2].nav, 1.0)
        self.assertAlmostEqual(result.portfolio_history.iloc[3].nav, 1.0)
        self.assertEqual(
            pd.Timestamp(result.event_log.iloc[0]["date"]), self.dates[3]
        )

    def test_merge_preserves_economic_value(self):
        panel = self.panel(
            prices=[10, 10, 20, 20, 20, 20], factors=[1, 1, 0.5, 0.5, 0.5, 0.5]
        )
        event = CorporateActionEvent(
            "MERGE", "AAA", CorporateActionType.SHARE_MERGE,
            effective_date=self.dates[2].date(), share_ratio=0.5, rounding_rule="EXACT",
            source="TEST", source_hash="merge-hash", verification_status="VERIFIED",
            factor_observation_date=self.dates[2].date(),
        )
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY)], [event]
        )
        self.assertEqual(result.positions_daily.query("date == @self.dates[2]").iloc[0].shares, 50)
        self.assertAlmostEqual(result.portfolio_history.iloc[2].nav, 1.0)

    def test_cash_dividend_moves_receivable_to_cash_without_changing_equity(self):
        panel = self.panel(
            prices=[10, 10, 9, 9, 9, 9], factors=[1, 1, 1.1, 1.1, 1.1, 1.1]
        )
        result = AccountBacktestEngine(self.config()).run(
            panel,
            [Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY)],
            [self.cash_event(self.dates)],
        )
        ex_day = result.portfolio_history.iloc[2]
        pay_day = result.portfolio_history.iloc[4]
        self.assertEqual(ex_day.receivables, 100.0)
        self.assertEqual(ex_day.cash, 0.0)
        self.assertAlmostEqual(ex_day.total_asset, 1000.0)
        self.assertEqual(pay_day.receivables, 0.0)
        self.assertEqual(pay_day.cash, 100.0)
        self.assertAlmostEqual(pay_day.total_asset, 1000.0)

    def test_record_date_entitlement_is_immutable_after_sale(self):
        panel = self.panel(
            prices=[10, 10, 9, 9, 9, 9], factors=[1, 1, 1.1, 1.1, 1.1, 1.1]
        )
        signals = [
            Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY),
            Signal(self.dates[1].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(self.config()).run(panel, signals, [self.cash_event(self.dates)])
        ex_day = result.portfolio_history.iloc[2]
        self.assertEqual(ex_day.receivables, 100.0)
        self.assertEqual(result.positions_daily.query("date == @self.dates[2]").iloc[0].shares, 0)

    def test_receivable_cannot_fund_purchase_before_pay_date(self):
        panel = self.panel(
            prices=[10, 10, 9, 9, 9, 9], factors=[1, 1, 1.1, 1.1, 1.1, 1.1]
        )
        signals = [
            Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY),
            Signal(self.dates[2].date(), "AAA", 1.0, SignalAction.BUY),
        ]
        result = AccountBacktestEngine(self.config()).run(panel, signals, [self.cash_event(self.dates)])
        self.assertEqual(result.orders.iloc[1].status, "REJECTED")
        self.assertEqual(result.orders.iloc[1].terminal_reason, "INSUFFICIENT_CASH")

    def test_duplicate_event_execution_is_blocked(self):
        event = self.cash_event(self.dates)
        panel = self.panel(factors=[1, 1, 1.1, 1.1, 1.1, 1.1])
        with self.assertRaisesRegex(ValueError, "duplicate corporate-action execution"):
            AccountBacktestEngine(self.config()).run(panel, [], [event, event])

    def test_share_event_adjusts_remaining_not_original_order_quantity(self):
        dates = self.dates
        panel = self.panel(
            prices=[10, 5, 5, 5, 5, 5], factors=[1, 2, 2, 2, 2, 2]
        )
        event = CorporateActionEvent(
            "PENDING-SPLIT", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[1].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="pending", verification_status="VERIFIED",
            factor_observation_date=dates[1].date(),
        )
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)], [event]
        )
        order = result.orders.iloc[0]
        self.assertEqual(order.original_quantity, 100)
        self.assertEqual(order.filled_quantity, 200)

    def test_cash_dividend_never_changes_share_quantity(self):
        panel = self.panel(
            prices=[10, 10, 9, 9, 9, 9], factors=[1, 1, 1.1, 1.1, 1.1, 1.1]
        )
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(self.dates[0].date(), "AAA", 1.0, SignalAction.BUY)],
            [self.cash_event(self.dates)],
        )
        held = result.positions_daily.query("symbol == 'AAA'").shares.tolist()
        self.assertTrue(all(value == 100 for value in held))


if __name__ == "__main__":
    unittest.main()
