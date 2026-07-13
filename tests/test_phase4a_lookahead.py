from __future__ import annotations

import unittest

import pandas as pd

from quant_lab.audit.lookahead import scan_source, scan_strategy_paths
from quant_lab.research.eligibility import evaluate_eligibility
from quant_lab.strategies.etf_momentum_trend import rank_and_build_targets


def ready_feature_panel(next_aaa_open: float | None) -> pd.DataFrame:
    dates = pd.to_datetime(["2023-06-29", "2023-06-30"])
    return pd.DataFrame(
        {
            "date": [dates[0], dates[0], dates[1], dates[1]],
            "symbol": ["AAA", "BBB", "AAA", "BBB"],
            "adj_close": [120.0, 110.0, 121.0, 111.0],
            "raw_open": [120.0, 110.0, next_aaa_open, 111.0],
            "symbol_observation_number": [120, 120, 121, 121],
            "momentum_60_5": [0.20, 0.10, 0.21, 0.11],
            "sma_120": [100.0, 100.0, 100.0, 100.0],
            "average_amount_20": [30_000_000.0] * 4,
        }
    )


class Phase4ALookaheadTest(unittest.TestCase):
    def eligibility(self, next_aaa_open: float | None) -> pd.DataFrame:
        return evaluate_eligibility(
            ready_feature_panel(next_aaa_open),
            list_dates={"AAA": "2020-01-01", "BBB": "2020-01-01"},
            trend_lookback=120,
            minimum_average_amount_cny=20_000_000.0,
            split_start="2023-06-29",
            split_end="2023-06-30",
        )

    def test_future_open_availability_does_not_change_t_day_eligibility(self):
        available = self.eligibility(121.0)
        unavailable = self.eligibility(None)
        first_date = pd.Timestamp("2023-06-29")
        left = available.loc[available["date"] == first_date, ["symbol", "eligible", "exclusion_reason"]]
        right = unavailable.loc[unavailable["date"] == first_date, ["symbol", "eligible", "exclusion_reason"]]
        pd.testing.assert_frame_equal(left.reset_index(drop=True), right.reset_index(drop=True))
        self.assertNotIn("next_open_available", available.columns)

    def test_future_open_availability_does_not_change_t_day_targets(self):
        first_date = pd.Timestamp("2023-06-29")
        outputs = []
        for next_open in (121.0, None):
            eligibility = self.eligibility(next_open)
            rankings, weights, _ = rank_and_build_targets(eligibility, [first_date], top_n=1)
            outputs.append((rankings.reset_index(drop=True), weights.reset_index(drop=True)))
        pd.testing.assert_frame_equal(outputs[0][0], outputs[1][0])
        pd.testing.assert_frame_equal(outputs[0][1], outputs[1][1])

    def test_static_scan_detects_future_fields_negative_shift_and_backfill(self):
        source = """
def bad(frame):
    frame['next_open_available'] = True
    frame['x'] = frame['price'].shift(-1)
    return frame.bfill()
"""
        rules = {item["rule"] for item in scan_source(source)}
        self.assertEqual(rules, {"FORBIDDEN_FUTURE_NAME", "NEGATIVE_SHIFT", "BACKWARD_FILL"})

    def test_live_strategy_decision_paths_pass_static_scan(self):
        root = __import__("pathlib").Path(__file__).resolve().parents[1]
        result = scan_strategy_paths(root)
        self.assertEqual(result["status"], "PASSED", result["findings"])


if __name__ == "__main__":
    unittest.main()
