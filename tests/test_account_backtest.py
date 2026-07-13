import unittest

import pandas as pd

from quant_lab.backtest.benchmark import benchmark_nav, compare_with_benchmark
from quant_lab.backtest.broker import Broker
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.costs import CostModel
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.order import Order, OrderSide, OrderStatus
from quant_lab.backtest.signal import Signal, SignalAction


class AccountBacktestTest(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2024-01-02", periods=5)
        self.panel = pd.DataFrame(
            {
                "date": self.dates,
                "symbol": ["510300"] * 5,
                "raw_open": [10.0, 10.0, 11.0, 12.0, 13.0],
                "raw_close": [10.0, 10.5, 11.5, 12.5, 13.5],
                "adj_close": [10.0, 10.5, 11.5, 12.5, 13.5],
            }
        )

    @staticmethod
    def config(commission=0.0, slippage=0.0):
        return AccountBacktestConfig(1000.0, commission, slippage, "510300", "t_plus_1_raw_open")

    def test_buy_reduces_cash_and_increases_position_value(self):
        signal = Signal(self.dates[0].date(), "510300", 0.5, SignalAction.BUY)
        result = AccountBacktestEngine(self.config()).run(self.panel, [signal])
        day_after_fill = result.portfolio_history.iloc[1]
        self.assertLess(day_after_fill["cash"], 1000.0)
        self.assertGreater(day_after_fill["market_value"], 0.0)
        self.assertEqual(result.trades.iloc[0]["side"], "BUY")

    def test_sell_reduces_position_and_increases_cash(self):
        signals = [
            Signal(self.dates[0].date(), "510300", 0.5, SignalAction.BUY),
            Signal(self.dates[2].date(), "510300", 0.0, SignalAction.SELL),
        ]
        result = AccountBacktestEngine(self.config()).run(self.panel, signals)
        self.assertGreater(result.portfolio_history.iloc[3]["cash"], result.portfolio_history.iloc[2]["cash"])
        self.assertEqual(result.portfolio_history.iloc[3]["market_value"], 0.0)
        self.assertEqual(result.trades["side"].tolist(), ["BUY", "SELL"])

    def test_commission_reduces_final_return(self):
        signals = [
            Signal(self.dates[0].date(), "510300", 0.5, SignalAction.BUY),
            Signal(self.dates[2].date(), "510300", 0.0, SignalAction.SELL),
        ]
        no_cost = AccountBacktestEngine(self.config()).run(self.panel, signals)
        with_cost = AccountBacktestEngine(self.config(commission=0.01)).run(self.panel, signals)
        self.assertLess(with_cost.metrics["total_return"], no_cost.metrics["total_return"])

    def test_slippage_changes_execution_price(self):
        signal = Signal(self.dates[0].date(), "510300", 0.2, SignalAction.BUY)
        result = AccountBacktestEngine(self.config(slippage=10.0)).run(self.panel, [signal])
        self.assertAlmostEqual(result.trades.iloc[0]["price"], 10.0 * 1.001)
        self.assertGreater(result.trades.iloc[0]["slippage"], 0.0)

    def test_signal_executes_at_next_raw_open_not_next_close(self):
        panel = self.panel.copy()
        panel.loc[1, "raw_open"] = 10.0
        panel.loc[1, "raw_close"] = 999.0
        signal = Signal(self.dates[0].date(), "510300", 0.1, SignalAction.BUY)
        result = AccountBacktestEngine(self.config()).run(panel, [signal])
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["date"]), self.dates[1])
        self.assertEqual(trade["reference_raw_open"], 10.0)
        self.assertEqual(trade["price"], 10.0)

    def test_empty_account_stays_at_one_nav(self):
        result = AccountBacktestEngine(self.config()).run(self.panel, [])
        self.assertTrue((result.portfolio_history["cash"] == 1000.0).all())
        self.assertTrue((result.portfolio_history["nav"] == 1.0).all())
        self.assertTrue(result.trades.empty)

    def test_full_weight_uses_maximum_affordable_integer_shares(self):
        signal = Signal(self.dates[0].date(), "510300", 1.0, SignalAction.BUY)
        result = AccountBacktestEngine(self.config(commission=0.001, slippage=5.0)).run(self.panel, [signal])
        self.assertEqual(result.orders.iloc[0]["status"], "FILLED")
        self.assertGreater(result.portfolio_history.iloc[1]["market_value"], 900.0)
        self.assertGreaterEqual(result.portfolio_history.iloc[1]["cash"], 0.0)

    def test_multi_day_position_is_marked_each_close(self):
        signal = Signal(self.dates[0].date(), "510300", 0.5, SignalAction.BUY)
        result = AccountBacktestEngine(self.config()).run(self.panel, [signal])
        values = result.portfolio_history.loc[1:, "market_value"]
        self.assertTrue(values.is_monotonic_increasing)
        self.assertEqual(len(result.trades), 1)

    def test_broker_rejects_insufficient_cash_and_position(self):
        broker = Broker(CostModel())
        buy = Order("510300", OrderSide.BUY, 100, self.dates[0].date())
        self.assertIsNone(broker.execute(buy, self.dates[1].date(), 10.0, available_cash=1.0, available_shares=0))
        self.assertEqual(buy.status, OrderStatus.REJECTED)
        sell = Order("510300", OrderSide.SELL, 10, self.dates[0].date())
        self.assertIsNone(broker.execute(sell, self.dates[1].date(), 10.0, available_cash=0.0, available_shares=5))
        self.assertEqual(sell.status, OrderStatus.REJECTED)

    def test_benchmark_alignment_and_excess_return(self):
        result = AccountBacktestEngine(self.config()).run(self.panel, [])
        benchmark = benchmark_nav(self.panel, "510300")
        comparison = compare_with_benchmark(result.portfolio_history, benchmark)
        self.assertEqual(len(comparison), len(self.panel))
        self.assertIn("excess_return", comparison.columns)
        self.assertLess(comparison["excess_return"].iloc[-1], 0.0)


if __name__ == "__main__":
    unittest.main()
