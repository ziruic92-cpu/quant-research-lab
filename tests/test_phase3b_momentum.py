from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction
from quant_lab.research.eligibility import evaluate_eligibility
from quant_lab.research.experiment import run_experiment
from quant_lab.research.features import build_momentum_trend_features
from quant_lab.research.rebalance import weekly_last_trading_dates
from quant_lab.strategies.etf_momentum_trend import rank_and_build_targets


def feature_panel(symbols=("AAA", "BBB", "CCC"), periods=130):
    dates = pd.bdate_range("2023-01-02", periods=periods)
    rows = []
    for offset, symbol in enumerate(symbols):
        for i, date in enumerate(dates):
            price = 100.0 + i + offset
            rows.append({
                "date": date, "symbol": symbol, "adj_close": price,
                "raw_open": price, "raw_close": price, "amount": 30_000_000.0,
            })
    return pd.DataFrame(rows)


class Phase3BMomentumTest(unittest.TestCase):
    def features(self, panel=None):
        return build_momentum_trend_features(
            feature_panel() if panel is None else panel,
            momentum_lookback=60, momentum_skip=5, trend_lookback=120, liquidity_lookback=20,
        )

    def test_momentum_60_5_formula_uses_symbol_observations(self):
        features = self.features()
        aaa = features.loc[features["symbol"] == "AAA"].reset_index(drop=True)
        expected = aaa.loc[55, "adj_close"] / aaa.loc[0, "adj_close"] - 1.0
        self.assertAlmostEqual(aaa.loc[60, "momentum_60_5"], expected)
        self.assertTrue(aaa.loc[:59, "momentum_60_5"].isna().all())

    def test_future_price_change_does_not_change_past_features(self):
        panel = feature_panel()
        before = self.features(panel)
        cutoff = pd.Timestamp("2023-05-01")
        panel.loc[panel["date"] > cutoff, "adj_close"] *= 100.0
        after = self.features(panel)
        cols = ["momentum_60_5", "sma_120", "average_amount_20"]
        pd.testing.assert_frame_equal(
            before.loc[before["date"] <= cutoff, cols].reset_index(drop=True),
            after.loc[after["date"] <= cutoff, cols].reset_index(drop=True),
        )

    def test_sma_120_includes_only_through_t(self):
        features = self.features()
        aaa = features.loc[features["symbol"] == "AAA"].reset_index(drop=True)
        self.assertTrue(aaa.loc[:118, "sma_120"].isna().all())
        self.assertAlmostEqual(aaa.loc[119, "sma_120"], np.mean(np.arange(100.0, 220.0)))

    def test_eligibility_enforces_history_listing_and_liquidity(self):
        features = self.features()
        end = features["date"].max().date().isoformat()
        eligible = evaluate_eligibility(
            features, list_dates={"AAA": "2023-01-01", "BBB": "2023-01-01", "CCC": "2025-01-01"},
            trend_lookback=120, minimum_average_amount_cny=20_000_000.0,
            split_start="2023-01-02", split_end=end,
        )
        early = eligible.loc[(eligible["symbol"] == "AAA")].iloc[50]
        self.assertFalse(early["history_ready"])
        self.assertFalse(early["eligible"])
        self.assertFalse(eligible.loc[eligible["symbol"] == "CCC", "listed"].any())
        self.assertTrue(eligible.loc[(eligible["symbol"] == "AAA") & eligible["history_ready"], "eligible"].any())
        low = features.copy()
        low.loc[low["symbol"] == "BBB", "amount"] = 1.0
        low_eligibility = evaluate_eligibility(
            self.features(low), list_dates={s: "2023-01-01" for s in ("AAA", "BBB", "CCC")},
            trend_lookback=120, minimum_average_amount_cny=20_000_000.0,
            split_start="2023-01-02", split_end=end,
        )
        self.assertFalse(low_eligibility.loc[low_eligibility["symbol"] == "BBB", "liquidity_pass"].iloc[-2])
        self.assertNotIn("next_open_available", eligible.columns)

    def test_ranking_tie_break_top_n_and_cash_slots(self):
        date = pd.Timestamp("2023-06-30")
        rows = pd.DataFrame({
            "date": [date] * 3, "symbol": ["BBB", "AAA", "CCC"],
            "eligible": [True, True, False], "momentum_60_5": [0.2, 0.2, 9.0],
        })
        rankings, weights, targets = rank_and_build_targets(rows, [date], top_n=3)
        self.assertEqual(rankings.sort_values("rank")["symbol"].tolist(), ["AAA", "BBB"])
        selected = weights.loc[weights["target_weight"] > 0]
        self.assertEqual(set(selected["symbol"]), {"AAA", "BBB"})
        self.assertAlmostEqual(weights["target_weight"].sum(), 2 / 3)
        self.assertLessEqual(sum(targets[0].weights.values()), 1.0)
        self.assertTrue((weights["target_weight"] >= 0).all())

    def test_forward_return_column_cannot_change_targets(self):
        date = pd.Timestamp("2023-06-30")
        rows = pd.DataFrame({
            "date": [date] * 2, "symbol": ["AAA", "BBB"], "eligible": [True, True],
            "momentum_60_5": [0.1, 0.2], "forward_return": [999.0, -999.0],
        })
        _, with_label, _ = rank_and_build_targets(rows, [date], top_n=1)
        _, without_label, _ = rank_and_build_targets(rows.drop(columns="forward_return"), [date], top_n=1)
        pd.testing.assert_frame_equal(with_label, without_label)

    def test_no_eligible_assets_means_full_cash(self):
        date = pd.Timestamp("2023-06-30")
        rows = pd.DataFrame({"date": [date], "symbol": ["AAA"], "eligible": [False], "momentum_60_5": [0.2]})
        _, weights, _ = rank_and_build_targets(rows, [date], top_n=3)
        self.assertEqual(float(weights["target_weight"].sum()), 0.0)

    def test_weekly_rebalance_uses_last_observed_session(self):
        dates = pd.to_datetime(["2023-09-25", "2023-09-26", "2023-09-27", "2023-09-28", "2023-10-09"])
        self.assertEqual(weekly_last_trading_dates(dates), [pd.Timestamp("2023-09-28"), pd.Timestamp("2023-10-09")])

    def test_account_uses_previous_close_when_held_symbol_has_no_bar(self):
        dates = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
        panel = pd.DataFrame({
            "date": [dates[0], dates[1], dates[2], dates[0], dates[2]],
            "symbol": ["AAA", "AAA", "AAA", "BBB", "BBB"],
            "raw_open": [10, 10, 10, 20, 20], "raw_close": [10, 10, 10, 20, 20],
        })
        config = AccountBacktestConfig(1000, 0, 0, "AAA", "t_plus_1_raw_open")
        signal = Signal(dates[0].date(), "BBB", 0.5, SignalAction.BUY)
        result = AccountBacktestEngine(config).run(panel, [signal])
        self.assertEqual(len(result.portfolio_history), 3)
        self.assertFalse(result.portfolio_history["nav"].isna().any())

    def test_prelisting_zero_target_is_noop(self):
        dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
        panel = pd.DataFrame({"date": dates, "symbol": ["AAA", "AAA"], "raw_open": [10, 10], "raw_close": [10, 10]})
        config = AccountBacktestConfig(1000, 0, 0, "AAA", "t_plus_1_raw_open")
        signals = [Signal(dates[0].date(), "LATE", 0.0, SignalAction.SELL)]
        result = AccountBacktestEngine(config).run(panel, signals)
        self.assertTrue(result.orders.empty)

    def test_corporate_action_adjusts_shares_without_fake_nav_jump(self):
        dates = pd.bdate_range("2024-01-02", periods=4)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 4,
            "raw_open": [10.0, 10.0, 5.0, 5.0], "raw_close": [10.0, 10.0, 5.0, 5.0],
            "adj_factor": [1.0, 1.0, 2.0, 2.0],
        })
        config = AccountBacktestConfig(1000, 0, 0, "AAA", "t_plus_1_raw_open", apply_corporate_actions=True)
        signal = Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)
        event = CorporateActionEvent(
            "AAA-SPLIT", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[2].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="test", verification_status="VERIFIED",
            factor_observation_date=dates[2].date(),
        )
        result = AccountBacktestEngine(config).run(panel, [signal], [event])
        self.assertAlmostEqual(result.portfolio_history.iloc[2]["nav"], 1.0)
        action = result.corporate_actions.iloc[0]
        self.assertEqual(action["old_shares"], 100)
        self.assertEqual(action["new_shares"], 200)

    def test_pending_order_quantity_adjusts_on_effective_date(self):
        dates = pd.bdate_range("2024-01-02", periods=3)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 3,
            "raw_open": [10.0, 5.0, 5.0], "raw_close": [10.0, 5.0, 5.0],
            "adj_factor": [1.0, 2.0, 2.0],
        })
        config = AccountBacktestConfig(1000, 0, 0, "AAA", "t_plus_1_raw_open", apply_corporate_actions=True)
        event = CorporateActionEvent(
            "AAA-SPLIT-PENDING", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[1].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="test", verification_status="VERIFIED",
            factor_observation_date=dates[1].date(),
        )
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)], [event]
        )
        self.assertEqual(result.trades.iloc[0]["quantity"], 200)
        self.assertAlmostEqual(result.portfolio_history.iloc[1]["nav"], 1.0)

    def test_holdout_split_cannot_run(self):
        with self.assertRaisesRegex(ValueError, "permits only development and validation"):
            run_experiment("configs/research/etf_momentum_trend_baseline.json", "holdout")

    def test_signal_on_split_last_day_has_no_fill(self):
        dates = pd.bdate_range("2024-01-02", periods=3)
        panel = pd.DataFrame({"date": dates, "symbol": ["AAA"] * 3, "raw_open": [10] * 3, "raw_close": [10] * 3})
        config = AccountBacktestConfig(1000, 0, 0, "AAA", "t_plus_1_raw_open")
        result = AccountBacktestEngine(config).run(
            panel, [Signal(dates[-1].date(), "AAA", 1.0, SignalAction.BUY)]
        )
        self.assertTrue(result.trades.empty)
        self.assertEqual(result.orders.iloc[0]["rejection_reason"], "NO_NEXT_TRADING_DAY")

    def test_phase3a_identity_remains_frozen(self):
        root = Path(__file__).resolve().parents[1]
        freeze = json.loads((root / "artifacts/diagnostics/research_data_date_mismatch/phase3a_freeze_record.json").read_text(encoding="utf-8"))
        self.assertEqual(freeze["dataset_id"], "38cc7be1392c33c1")
        self.assertEqual(freeze["content_hash"], "38cc7be1392c33c1eb551e83c705ebf663f91da5464149e81fba192b9a36d45e")


if __name__ == "__main__":
    unittest.main()
