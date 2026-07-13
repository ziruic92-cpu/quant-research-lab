import unittest

import pandas as pd

from quant_lab.analysis.factor import add_forward_return_label, daily_information_coefficient
from quant_lab.backtest.portfolio import top_quantile_long_only_returns
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.technical import add_momentum_factor, add_simple_returns


class FactorPipelineTest(unittest.TestCase):
    def test_synthetic_panel_schema(self):
        panel = make_price_panel(symbols=["AAA", "BBB"], periods=30, seed=1)
        expected = {"date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "amount"}
        self.assertTrue(expected.issubset(panel.columns))
        self.assertEqual(panel["symbol"].nunique(), 2)
        self.assertEqual(panel["date"].nunique(), 30)

    def test_momentum_uses_past_prices(self):
        panel = make_price_panel(symbols=["AAA"], periods=40, seed=1)
        panel = add_momentum_factor(panel, lookback=5, skip=1, name="mom_5d")
        ordered = panel.sort_values(["symbol", "date"]).reset_index(drop=True)
        idx = 10
        expected = ordered.loc[idx - 1, "adj_close"] / ordered.loc[idx - 6, "adj_close"] - 1
        self.assertAlmostEqual(ordered.loc[idx, "mom_5d"], expected)

    def test_rank_ic_and_portfolio_outputs(self):
        panel = make_price_panel(periods=80, seed=2)
        panel = add_simple_returns(panel)
        panel = add_momentum_factor(panel, lookback=10, skip=1, name="mom_10d")
        panel = add_forward_return_label(panel, horizon=5, name="fwd_ret_5d")

        ic = daily_information_coefficient(panel, "mom_10d", "fwd_ret_5d", method="spearman")
        self.assertIsInstance(ic, pd.DataFrame)
        self.assertIn("ic", ic.columns)
        self.assertGreater(ic["ic"].notna().sum(), 0)

        returns = top_quantile_long_only_returns(
            panel,
            factor_col="mom_10d",
            forward_return_col="fwd_ret_5d",
            top_quantile=0.4,
            transaction_cost_bps=10,
        )
        self.assertIn("net_return", returns.columns)
        self.assertIn("nav", returns.columns)
        self.assertGreater(len(returns), 0)


if __name__ == "__main__":
    unittest.main()
