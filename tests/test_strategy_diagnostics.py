from __future__ import annotations

import unittest

import pandas as pd

from quant_lab.research.strategy_diagnostics import (
    annual_path_metrics,
    comparative_path_metrics,
    comparative_regime_metrics,
    derive_vwap_execution_panel,
    expanding_validation_windows,
    monthly_start_horizons,
    point_in_time_regime_metrics,
    rolling_comparative_metrics,
    rolling_path_metrics,
    shift_rebalance_dates,
)


class StrategyDiagnosticsTest(unittest.TestCase):
    def history(self, periods: int = 520) -> pd.DataFrame:
        dates = pd.bdate_range("2021-01-04", periods=periods)
        returns = pd.Series([0.0] + [0.001] * (periods - 1))
        return pd.DataFrame({
            "date": dates,
            "daily_return": returns,
            "nav": (1.0 + returns).cumprod(),
        })

    def test_annual_and_rolling_windows_are_path_based(self):
        history = self.history()
        annual = annual_path_metrics(history)
        rolling = rolling_path_metrics(history)
        self.assertGreaterEqual(len(annual), 2)
        self.assertEqual(set(rolling["window"]), {"12m", "24m"})
        self.assertTrue((rolling["total_return"] > 0).all())

    def test_comparative_rolling_includes_36_months_and_relative_metrics(self):
        strategy = self.history(800)
        primary = strategy.copy()
        primary["daily_return"] = [0.0] + [0.0005] * 799
        primary["nav"] = (1.0 + primary["daily_return"]).cumprod()
        rolling = rolling_comparative_metrics(
            strategy,
            primary,
            windows={"12m": 252, "24m": 504, "36m": 756},
        )
        self.assertEqual(set(rolling["window"]), {"12m", "24m", "36m"})
        self.assertTrue((rolling["excess_vs_primary"] > 0).all())
        self.assertTrue((rolling["beat_primary"] == True).all())  # noqa: E712
        self.assertIn("calmar_ratio", rolling.columns)
        self.assertTrue(rolling["maximum_drawdown"].eq(0.0).all())

    def test_comparative_path_reports_cash_and_cost_counterfactuals(self):
        strategy = self.history(300)
        primary = strategy.copy()
        primary["daily_return"] = [0.0] + [0.0005] * 299
        primary["nav"] = (1.0 + primary["daily_return"]).cumprod()
        zero_cost = strategy.copy()
        zero_cost["daily_return"] = [0.0] + [0.0011] * 299
        zero_cost["nav"] = (1.0 + zero_cost["daily_return"]).cumprod()
        stress = strategy.copy()
        stress["daily_return"] = [0.0] + [0.0009] * 299
        stress["nav"] = (1.0 + stress["daily_return"]).cumprod()
        metrics = comparative_path_metrics(
            strategy, primary, zero_cost_history=zero_cost, stress_history=stress
        )
        self.assertGreater(metrics["excess_vs_primary"], 0.0)
        self.assertGreater(metrics["excess_vs_cash"], 0.0)
        self.assertGreater(metrics["cost_drag"], 0.0)
        self.assertGreater(metrics["stress_return_degradation"], 0.0)

    def test_regime_labels_do_not_change_before_future_price_edit(self):
        history = self.history(300)
        prices = pd.DataFrame({
            "date": history["date"],
            "adj_close": [100.0 + index * 0.1 for index in range(len(history))],
        })
        cutoff = history["date"].iloc[220]
        before, _ = point_in_time_regime_metrics(history, prices)
        prices.loc[prices["date"] > cutoff, "adj_close"] *= 100.0
        after, _ = point_in_time_regime_metrics(history, prices)
        pd.testing.assert_series_equal(
            before.loc[before["date"] <= cutoff, "regime"].reset_index(drop=True),
            after.loc[after["date"] <= cutoff, "regime"].reset_index(drop=True),
        )

    def test_comparative_regime_reports_benchmark_and_capture(self):
        strategy = self.history(300)
        primary = strategy.copy()
        primary["daily_return"] = [0.0] + [0.0005 if index % 2 else -0.0003 for index in range(1, 300)]
        primary["nav"] = (1.0 + primary["daily_return"]).cumprod()
        prices = pd.DataFrame({
            "date": strategy["date"],
            "adj_close": 100.0 * (1.0 + primary["daily_return"]).cumprod(),
        })
        _, regime, capture = comparative_regime_metrics(strategy, primary, prices, lookback=20)
        self.assertIn("benchmark_compounded_return", regime.columns)
        self.assertIn("excess_return", regime.columns)
        self.assertEqual(set(capture["market_subset"]), {"UP", "DOWN"})
        self.assertIn("capture_ratio", capture.columns)

    def test_monthly_start_and_expanding_windows_are_strictly_bounded(self):
        sessions = list(pd.bdate_range("2018-01-02", "2023-12-29"))
        windows = monthly_start_horizons(sessions, horizons_years=(1, 2, 3))
        self.assertEqual(set(windows["horizon_years"]), {1, 2, 3})
        self.assertLess(pd.to_datetime(windows["end_date"]).max(), pd.Timestamp("2024-01-01"))
        folds = expanding_validation_windows(2018, (2020, 2021, 2022, 2023))
        self.assertEqual(folds["validation_year"].tolist(), [2020, 2021, 2022, 2023])
        self.assertEqual(folds.iloc[-1]["training_end"], "2022-12-31")

    def test_vwap_execution_panel_preserves_raw_data_and_flags_invalid_rows(self):
        panel = pd.DataFrame({
            "date": pd.to_datetime(["2023-01-03", "2023-01-04"]),
            "symbol": ["AAA", "AAA"],
            "raw_open": [10.0, 10.0],
            "raw_low": [9.0, 9.0],
            "raw_high": [11.0, 11.0],
            "raw_close": [10.0, 10.0],
            "volume": [100.0, 100.0],
            "amount": [1000.0, 2000.0],
        })
        transformed, audit = derive_vwap_execution_panel(panel)
        self.assertEqual(transformed.loc[0, "raw_open"], 10.0)
        self.assertTrue(pd.isna(transformed.loc[1, "raw_open"]))
        self.assertEqual(audit["invalid_vwap_rows"], 1)
        self.assertEqual(panel.loc[1, "raw_open"], 10.0)

    def test_rebalance_shift_uses_observed_sessions(self):
        sessions = list(pd.bdate_range("2023-01-02", periods=10))
        base = [sessions[4], sessions[9]]
        self.assertEqual(shift_rebalance_dates(base, sessions, -1), [sessions[3], sessions[8]])
        self.assertEqual(shift_rebalance_dates(base, sessions, 1), [sessions[5]])


if __name__ == "__main__":
    unittest.main()
