import unittest

from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.library import build_factor_panel
from quant_lab.factors.technical import add_log_returns, add_rsi_factor, add_volatility_factor


class TechnicalFactorsTest(unittest.TestCase):
    def test_factor_library_adds_expected_columns(self):
        panel = make_price_panel(periods=60, seed=4)
        out = build_factor_panel(panel)
        expected = {"ret_1d", "mom_20d", "rev_5d", "vol_20d", "ma_ratio_5_20", "rsi_14d"}
        self.assertTrue(expected.issubset(out.columns))

    def test_log_volatility_and_rsi_have_values(self):
        panel = make_price_panel(periods=80, seed=5)
        out = add_log_returns(panel)
        out = add_volatility_factor(out, lookback=10)
        out = add_rsi_factor(out, lookback=14)
        self.assertGreater(out["log_ret_1d"].notna().sum(), 0)
        self.assertGreater(out["vol_10d"].notna().sum(), 0)
        self.assertGreater(out["rsi_14d"].notna().sum(), 0)


if __name__ == "__main__":
    unittest.main()
