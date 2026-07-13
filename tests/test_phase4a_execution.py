import unittest

import pandas as pd

from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction


class Phase4AExecutionGoldenTest(unittest.TestCase):
    def config(self, **overrides):
        values = dict(
            initial_cash=10_000.0,
            commission_rate=0.0,
            slippage_bps=0.0,
            benchmark="AAA",
            execution_rule="t_plus_1_raw_open",
            engine_version="1.1.0-audited",
        )
        values.update(overrides)
        return AccountBacktestConfig(**values)

    @staticmethod
    def panel(periods=6, symbols=("AAA",), price=10.0, volume=10_000):
        dates = pd.bdate_range("2023-02-01", periods=periods)
        rows = []
        for current_date in dates:
            for offset, symbol in enumerate(symbols):
                rows.append({
                    "date": current_date, "symbol": symbol,
                    "raw_open": price * (offset + 1), "raw_close": price * (offset + 1),
                    "volume": volume, "adj_factor": 1.0,
                })
        return pd.DataFrame(rows), dates

    def test_01_all_cash_path(self):
        panel, _ = self.panel()
        result = AccountBacktestEngine(self.config()).run(panel, [])
        self.assertTrue((result.portfolio_history.nav == 1.0).all())
        self.assertTrue(result.trades.empty)

    def test_02_buy_settlement(self):
        panel, dates = self.panel()
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY)]
        )
        self.assertEqual(result.trades.iloc[0].quantity, 500)
        self.assertEqual(result.portfolio_history.iloc[1].cash, 5000.0)

    def test_03_sell_settlement(self):
        panel, dates = self.panel()
        signals = [
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY),
            Signal(dates[1].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(self.config()).run(panel, signals)
        self.assertEqual(result.trades.side.tolist(), ["BUY", "SELL"])
        self.assertEqual(result.portfolio_history.iloc[2].cash, 10_000.0)

    def test_04_minimum_commission_is_deducted_once(self):
        panel, dates = self.panel()
        config = self.config(initial_cash=1000, minimum_commission_per_order=5.0)
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 0.1, SignalAction.BUY)]
        )
        self.assertEqual(result.trades.iloc[0].commission, 5.0)
        self.assertEqual(result.portfolio_history.iloc[1].cash, 895.0)

    def test_05_slippage_direction_and_no_double_charge(self):
        panel, dates = self.panel()
        config = self.config(slippage_bps=10.0)
        signals = [
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY),
            Signal(dates[1].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(config).run(panel, signals)
        self.assertAlmostEqual(result.trades.iloc[0].price, 10.01)
        self.assertAlmostEqual(result.trades.iloc[1].price, 9.99)
        expected_cash = 10_000 - result.trades.iloc[0].notional + result.trades.iloc[1].notional
        self.assertAlmostEqual(result.portfolio_history.iloc[2].cash, expected_cash)

    def test_06_gap_up_cash_failure_is_atomic(self):
        panel, dates = self.panel()
        panel.loc[panel.date == dates[1], "raw_open"] = 20.0
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)]
        )
        self.assertTrue(result.trades.empty)
        self.assertEqual(result.orders.iloc[0].terminal_reason, "INSUFFICIENT_CASH")
        self.assertTrue((result.portfolio_history.cash == 10_000).all())

    def test_07_lot_rounding(self):
        panel, dates = self.panel()
        result = AccountBacktestEngine(self.config(lot_size=100)).run(
            panel, [Signal(dates[0].date(), "AAA", 0.33, SignalAction.BUY)]
        )
        self.assertEqual(result.trades.iloc[0].quantity, 300)

    def test_08_full_liquidation_allows_corporate_action_odd_lot(self):
        panel, dates = self.panel()
        panel["adj_factor"] = [1.0, 1.0, 1.5, 1.5, 1.5, 1.5]
        panel.loc[panel.date >= dates[2], ["raw_open", "raw_close"]] = 10 / 1.5
        event = CorporateActionEvent(
            "ODD-SPLIT", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[2].date(), share_ratio=1.5, rounding_rule="EXACT",
            source="TEST", source_hash="odd", verification_status="VERIFIED",
            factor_observation_date=dates[2].date(),
        )
        signals = [
            Signal(dates[0].date(), "AAA", 0.1, SignalAction.BUY),
            Signal(dates[2].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(
            self.config(lot_size=100, apply_corporate_actions=True)
        ).run(panel, signals, [event])
        self.assertEqual(result.trades.iloc[-1].quantity, 150)

    def test_09_missing_open_rejects_without_carry(self):
        panel, dates = self.panel()
        panel.loc[panel.date == dates[1], "raw_open"] = float("nan")
        result = AccountBacktestEngine(self.config()).run(
            panel, [Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY)]
        )
        self.assertEqual(result.orders.iloc[0].terminal_reason, "NO_OPEN_ON_ELIGIBLE_DATE")
        self.assertTrue(result.trades.empty)

    def test_10_partial_cancel_uses_lagged_adv(self):
        panel, dates = self.panel(volume=1000)
        config = self.config(
            lot_size=100, max_volume_participation=0.1,
            partial_fill_policy="partial_cancel", liquidity_lookback=1,
        )
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)]
        )
        self.assertEqual(result.trades.iloc[0].quantity, 100)
        self.assertEqual(result.orders.iloc[0].status, "CANCELLED")
        self.assertEqual(result.orders.iloc[0].cancelled_quantity, 900)

    def test_11_capacity_reject_policy(self):
        panel, dates = self.panel(volume=1000)
        config = self.config(
            lot_size=100, max_volume_participation=0.1,
            partial_fill_policy="reject", liquidity_lookback=1,
        )
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)]
        )
        self.assertTrue(result.trades.empty)
        self.assertEqual(result.orders.iloc[0].terminal_reason, "INSUFFICIENT_LAGGED_CAPACITY")

    def test_12_carry_forward_fills_on_multiple_days(self):
        panel, dates = self.panel(periods=5, volume=1000)
        config = self.config(
            lot_size=100, max_volume_participation=0.1,
            partial_fill_policy="carry_forward", liquidity_lookback=1,
        )
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 0.3, SignalAction.BUY)]
        )
        self.assertEqual(result.trades.quantity.tolist(), [100, 100, 100])
        self.assertEqual(result.orders.iloc[0].status, "FILLED")

    def test_13_new_target_cancels_old_carry_forward(self):
        panel, dates = self.panel(periods=5, volume=1000)
        config = self.config(
            lot_size=100, max_volume_participation=0.1,
            partial_fill_policy="carry_forward", liquidity_lookback=1,
        )
        signals = [
            Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY),
            Signal(dates[1].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(config).run(panel, signals)
        self.assertEqual(result.trades.side.tolist(), ["BUY", "SELL"])
        self.assertEqual(result.orders.iloc[0].terminal_reason, "SUPERSEDED_BY_NEW_TARGET")

    def test_same_decision_sell_and_buy_do_not_cancel_each_other(self):
        panel, dates = self.panel(periods=5)
        signals = [
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.SELL),
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY),
        ]
        result = AccountBacktestEngine(self.config()).run(panel, signals)
        self.assertEqual(result.trades.side.tolist(), ["BUY"])
        self.assertEqual(result.orders.iloc[0].status, "FILLED")

    def test_14_sell_orders_execute_before_buy_orders(self):
        panel, dates = self.panel(symbols=("AAA", "BBB"))
        signals = [
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY),
            Signal(dates[1].date(), "BBB", 0.5, SignalAction.BUY),
            Signal(dates[1].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(self.config()).run(panel, signals)
        day_two = result.trades[result.trades.date == dates[2].date()]
        self.assertEqual(day_two.side.tolist(), ["SELL", "BUY"])

    def test_15_execution_day_volume_cannot_change_capacity(self):
        panel, dates = self.panel(volume=1000)
        changed = panel.copy()
        changed.loc[changed.date == dates[1], "volume"] = 10_000_000
        config = self.config(
            lot_size=100, max_volume_participation=0.1,
            partial_fill_policy="partial_cancel", liquidity_lookback=1,
        )
        signal = [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)]
        baseline = AccountBacktestEngine(config).run(panel, signal)
        perturbed = AccountBacktestEngine(config).run(changed, signal)
        self.assertEqual(baseline.trades.quantity.tolist(), perturbed.trades.quantity.tolist())

    def test_16_fee_ledger_reconciles_fill_components(self):
        panel, dates = self.panel()
        config = self.config(
            commission_rate=0.001, exchange_fee_rate=0.0001,
            transfer_fee_rate=0.0002, stamp_duty_rate_buy=0.0003,
            other_fee_rate=0.0004,
        )
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 0.2, SignalAction.BUY)]
        )
        fill = result.trades.iloc[0]
        components = fill.commission + fill.exchange_fee + fill.transfer_fee + fill.stamp_duty + fill.other_fee
        self.assertAlmostEqual(fill.total_fees, components)
        self.assertEqual(result.fee_ledger.iloc[0].assumption_status, "RESEARCH_ASSUMPTION")


if __name__ == "__main__":
    unittest.main()
