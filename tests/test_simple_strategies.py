from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from quant_lab.research.simple_strategies import (
    build_simple_strategy_features,
    build_simple_strategy_targets,
)


def make_panel(periods: int = 150) -> pd.DataFrame:
    dates = pd.bdate_range("2023-01-02", periods=periods)
    rows = []
    paths = {
        "UP": np.linspace(100.0, 180.0, periods),
        "DOWN": np.linspace(180.0, 100.0, periods),
        "CALM": 100.0 + np.sin(np.arange(periods) / 20.0),
    }
    for symbol, prices in paths.items():
        for date, price in zip(dates, prices):
            rows.append({
                "date": date,
                "symbol": symbol,
                "adj_close": float(price),
                "amount": 50_000_000.0,
            })
    return pd.DataFrame(rows)


class SimpleStrategiesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.panel = make_panel()
        self.features = build_simple_strategy_features(self.panel)
        self.last_date = self.features["date"].max()
        self.list_dates = {symbol: "2023-01-01" for symbol in self.panel["symbol"].unique()}

    def targets(self, strategy: dict):
        return build_simple_strategy_targets(
            self.features,
            [self.last_date],
            strategy=strategy,
            list_dates=self.list_dates,
            minimum_average_amount_cny=20_000_000.0,
            split_start="2023-01-02",
            split_end=self.last_date.date().isoformat(),
        )

    def test_features_are_point_in_time(self):
        cutoff = pd.Timestamp("2023-06-01")
        changed = self.panel.copy()
        changed.loc[changed["date"] > cutoff, "adj_close"] *= 100.0
        after = build_simple_strategy_features(changed)
        columns = [
            "momentum", "short_return", "trend_strength",
            "annualized_volatility", "volatility_adjusted_momentum",
        ]
        pd.testing.assert_frame_equal(
            self.features.loc[self.features["date"] <= cutoff, columns].reset_index(drop=True),
            after.loc[after["date"] <= cutoff, columns].reset_index(drop=True),
        )

    def test_feature_formulas_use_each_symbols_history(self):
        up = self.features.loc[self.features["symbol"] == "UP"].reset_index(drop=True)
        expected_momentum = up.loc[144, "adj_close"] / up.loc[89, "adj_close"] - 1.0
        expected_short = up.loc[149, "adj_close"] / up.loc[144, "adj_close"] - 1.0
        self.assertAlmostEqual(up.loc[149, "momentum"], expected_momentum)
        self.assertAlmostEqual(up.loc[149, "short_return"], expected_short)
        self.assertTrue(up.loc[:59, "momentum"].isna().all())

    def test_cross_sectional_momentum_selects_winner(self):
        _, weights, _ = self.targets({
            "name": "cross_sectional_momentum", "score": "momentum",
            "top_n": 1, "weighting": "equal_top_n", "require_positive_trend": False,
        })
        selected = weights.loc[weights["target_weight"] > 0, "symbol"].tolist()
        self.assertEqual(selected, ["UP"])

    def test_short_term_reversal_selects_recent_laggard(self):
        _, weights, _ = self.targets({
            "name": "short_term_reversal", "score": "negative_short_return",
            "top_n": 1, "weighting": "equal_top_n", "require_positive_trend": False,
        })
        selected = weights.loc[weights["target_weight"] > 0, "symbol"].tolist()
        self.assertEqual(selected, ["DOWN"])

    def test_positive_trend_filter_preserves_cash_slots(self):
        _, weights, targets = self.targets({
            "name": "momentum_trend", "score": "momentum",
            "top_n": 3, "weighting": "equal_top_n", "require_positive_trend": True,
        })
        self.assertEqual(float(weights.loc[weights["symbol"] == "DOWN", "target_weight"].iloc[0]), 0.0)
        self.assertLess(float(weights["target_weight"].sum()), 1.0)
        self.assertAlmostEqual(sum(targets[0].weights.values()), float(weights["target_weight"].sum()))

    def test_inverse_volatility_gives_calm_asset_larger_weight(self):
        _, weights, _ = self.targets({
            "name": "inverse_volatility", "score": "inverse_volatility",
            "top_n": 10, "weighting": "inverse_volatility_all", "require_positive_trend": False,
        })
        positive = weights.loc[weights["target_weight"] > 0].set_index("symbol")["target_weight"]
        self.assertAlmostEqual(float(positive.sum()), 1.0)
        self.assertGreater(float(positive["CALM"]), float(positive["UP"]))

    def test_forward_label_cannot_change_targets(self):
        strategy = {
            "name": "low_volatility", "score": "negative_volatility",
            "top_n": 2, "weighting": "equal_top_n", "require_positive_trend": False,
        }
        _, before, _ = self.targets(strategy)
        changed = self.features.assign(forward_return=np.arange(len(self.features)) * 999.0)
        _, after, _ = build_simple_strategy_targets(
            changed,
            [self.last_date],
            strategy=strategy,
            list_dates=self.list_dates,
            minimum_average_amount_cny=20_000_000.0,
            split_start="2023-01-02",
            split_end=self.last_date.date().isoformat(),
        )
        pd.testing.assert_frame_equal(before, after)


if __name__ == "__main__":
    unittest.main()
