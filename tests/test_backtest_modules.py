import unittest

import pandas as pd

from quant_lab.analysis.factor import add_forward_return_label
from quant_lab.backtest.costs import calculate_turnover
from quant_lab.backtest.engine import run_factor_backtest
from quant_lab.backtest.performance import performance_summary
from quant_lab.backtest.portfolio import (
    compute_holding_period_portfolio_returns,
    compute_portfolio_returns,
    infer_forward_return_horizon,
)
from quant_lab.backtest.weights import build_long_short_quantile_weights, build_top_quantile_weights
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.technical import add_momentum_factor


class BacktestModulesTest(unittest.TestCase):
    def setUp(self):
        panel = make_price_panel(periods=90, seed=8)
        panel = add_momentum_factor(panel, lookback=10, skip=1, name="mom_10d")
        self.panel = add_forward_return_label(panel, horizon=5, name="fwd_ret_5d")

    def test_weights_and_turnover(self):
        weights = build_top_quantile_weights(self.panel, "mom_10d", top_quantile=0.4)
        long_short = build_long_short_quantile_weights(self.panel, "mom_10d", quantile=0.3)
        turnover = calculate_turnover(weights)
        self.assertGreater(len(weights), 0)
        self.assertTrue((weights.groupby("date")["weight"].sum().round(10) == 1).all())
        self.assertGreater(len(long_short), 0)
        self.assertIn("turnover", turnover.columns)

    def test_portfolio_returns_and_summary(self):
        weights = build_top_quantile_weights(self.panel, "mom_10d", top_quantile=0.4)
        returns = compute_portfolio_returns(weights, self.panel, "fwd_ret_5d", transaction_cost_bps=5)
        summary = performance_summary(returns)
        self.assertIn("net_return", returns.columns)
        self.assertIn("transaction_cost", returns.columns)
        self.assertIn("sharpe", summary)

    def test_holding_period_returns_use_non_overlapping_rebalances(self):
        dates = pd.bdate_range("2024-01-01", periods=10)
        weights = pd.DataFrame(
            {
                "date": dates,
                "symbol": ["AAA"] * len(dates),
                "weight": [1.0] * len(dates),
            }
        )
        returns = pd.DataFrame(
            {
                "date": dates,
                "symbol": ["AAA"] * len(dates),
                "fwd_ret_5d": [0.01] * len(dates),
            }
        )

        out = compute_holding_period_portfolio_returns(
            weights,
            returns,
            return_col="fwd_ret_5d",
            holding_period=5,
            transaction_cost_bps=0,
        )

        self.assertEqual(len(out), 2)
        self.assertEqual(out["holding_period"].unique().tolist(), [5])
        self.assertEqual(out["rebalance_every"].unique().tolist(), [5])
        self.assertAlmostEqual(out["nav"].iloc[-1], (1.01) ** 2)

    def test_forward_return_horizon_inference(self):
        self.assertEqual(infer_forward_return_horizon("fwd_ret_5d"), 5)
        self.assertEqual(infer_forward_return_horizon("daily_return"), 1)

    def test_backtest_engine(self):
        result = run_factor_backtest(
            self.panel,
            factor_col="mom_10d",
            forward_return_col="fwd_ret_5d",
            mode="long_only",
            quantile=0.4,
        )
        self.assertIsInstance(result["returns"], pd.DataFrame)
        self.assertIn("summary", result)
        self.assertEqual(result["returns"]["holding_period"].dropna().unique().tolist(), [5])
        self.assertEqual(result["summary"]["periods_per_year"], 252 / 5)


if __name__ == "__main__":
    unittest.main()
