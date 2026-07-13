import unittest

import pandas as pd

from quant_lab.audit.reference_ledger import reconcile_ledgers, replay_reference_ledger
from quant_lab.backtest.config import AccountBacktestConfig
from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.backtest.signal import Signal, SignalAction


class Phase4AReferenceLedgerTest(unittest.TestCase):
    def test_independent_decimal_ledger_matches_costed_account(self):
        dates = pd.bdate_range("2023-03-01", periods=5)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 5,
            "raw_open": [10, 10, 11, 12, 13], "raw_close": [10, 11, 12, 13, 14],
        })
        config = AccountBacktestConfig(
            1000, 0.0003, 5.0, "AAA", "t_plus_1_raw_open",
            minimum_commission_per_order=1.0,
        )
        signals = [
            Signal(dates[0].date(), "AAA", 0.5, SignalAction.BUY),
            Signal(dates[2].date(), "AAA", 0.0, SignalAction.SELL),
        ]
        primary = AccountBacktestEngine(config).run(panel, signals)
        reference = replay_reference_ledger(
            config.initial_cash, primary.trades, primary.event_log, panel
        )
        audit = reconcile_ledgers(primary, reference)
        self.assertEqual(audit["status"], "PASSED")

    def test_independent_ledger_matches_split_and_receivable(self):
        dates = pd.bdate_range("2023-04-03", periods=7)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 7,
            "raw_open": [10, 10, 5, 4.5, 4.5, 4.5, 4.5],
            "raw_close": [10, 10, 5, 4.5, 4.5, 4.5, 4.5],
            "adj_factor": [1, 1, 2, 2.2, 2.2, 2.2, 2.2],
        })
        split = CorporateActionEvent(
            "S1", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[2].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="s", verification_status="VERIFIED",
            factor_observation_date=dates[2].date(),
        )
        dividend = CorporateActionEvent(
            "D1", "AAA", CorporateActionType.CASH_DISTRIBUTION,
            record_date=dates[2].date(), ex_date=dates[3].date(), pay_date=dates[5].date(),
            cash_per_share=0.5, source="TEST", source_hash="d", verification_status="VERIFIED",
            factor_observation_date=dates[3].date(),
        )
        config = AccountBacktestConfig(
            1000, 0, 0, "AAA", "t_plus_1_raw_open", apply_corporate_actions=True
        )
        primary = AccountBacktestEngine(config).run(
            panel, [Signal(dates[0].date(), "AAA", 1.0, SignalAction.BUY)], [split, dividend]
        )
        reference = replay_reference_ledger(
            config.initial_cash, primary.trades, primary.event_log, panel
        )
        audit = reconcile_ledgers(primary, reference)
        self.assertEqual(audit["status"], "PASSED")
        self.assertEqual(audit["max_position_difference"], 0)


if __name__ == "__main__":
    unittest.main()
