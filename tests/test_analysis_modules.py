import unittest

from quant_lab.analysis.factor import add_forward_return_label
from quant_lab.analysis.ic import daily_information_coefficient, information_coefficient_summary
from quant_lab.analysis.quantile import quantile_return_analysis, top_bottom_spread
from quant_lab.analysis.turnover import factor_coverage, factor_rank_autocorrelation, quantile_turnover
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.technical import add_momentum_factor


class AnalysisModulesTest(unittest.TestCase):
    def setUp(self):
        panel = make_price_panel(periods=100, seed=6)
        panel = add_momentum_factor(panel, lookback=10, skip=1, name="mom_10d")
        self.panel = add_forward_return_label(panel, horizon=5, name="fwd_ret_5d")

    def test_ic_summary(self):
        ic = daily_information_coefficient(self.panel, "mom_10d", "fwd_ret_5d", min_periods=3)
        summary = information_coefficient_summary(ic)
        self.assertIn("mean", summary)
        self.assertGreater(summary["n_days"], 0)

    def test_quantile_spread(self):
        quantiles = quantile_return_analysis(self.panel, "mom_10d", "fwd_ret_5d", n_quantiles=3, min_periods=3)
        spread = top_bottom_spread(quantiles)
        self.assertGreater(len(quantiles), 0)
        self.assertIn("spread", spread.columns)

    def test_turnover_diagnostics(self):
        coverage = factor_coverage(self.panel, "mom_10d")
        rank_ac = factor_rank_autocorrelation(self.panel, "mom_10d")
        turnover = quantile_turnover(self.panel, "mom_10d", quantile=3, n_quantiles=3)
        self.assertIn("coverage", coverage.columns)
        self.assertIn("rank_autocorr", rank_ac.columns)
        self.assertIn("turnover", turnover.columns)


if __name__ == "__main__":
    unittest.main()
