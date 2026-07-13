import math
import unittest

import pandas as pd

from quant_lab.audit.metrics import audited_metrics, max_drawdown_duration


class Phase4AMetricsTest(unittest.TestCase):
    def test_zero_volatility_ratios_are_nan(self):
        dates = pd.bdate_range("2023-01-02", periods=4)
        history = pd.DataFrame({
            "date": dates, "daily_return": [0.0] * 4, "nav": [1.0] * 4,
            "total_asset": [100.0] * 4,
        })
        result = audited_metrics(history, pd.DataFrame(), history, history)
        self.assertTrue(math.isnan(result["sharpe_ratio"]))
        self.assertTrue(math.isnan(result["sortino_ratio"]))

    def test_cost_drag_uses_terminal_nav_difference(self):
        dates = pd.bdate_range("2023-01-02", periods=3)
        history = pd.DataFrame({
            "date": dates, "daily_return": [0.0, -0.01, 0.0],
            "nav": [1.0, 0.99, 0.99], "total_asset": [100, 99, 99],
        })
        benchmark = history.assign(nav=[1.0, 1.0, 1.0], daily_return=[0.0, 0.0, 0.0])
        zero_cost = history.assign(nav=[1.0, 1.01, 1.02])
        result = audited_metrics(history, pd.DataFrame(), benchmark, zero_cost)
        self.assertAlmostEqual(result["cost_drag"], 0.03)

    def test_drawdown_duration_counts_trading_rows(self):
        self.assertEqual(max_drawdown_duration(pd.Series([0.0, -0.1, -0.2, 0.0, -0.1])), 2)


if __name__ == "__main__":
    unittest.main()
