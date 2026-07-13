import unittest

import pandas as pd

from quant_lab.audit.buy_hold import adjusted_close_reinvestment_audit
from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType


class Phase4ABuyHoldAuditTest(unittest.TestCase):
    def test_cash_reinvestment_matches_adjusted_close(self):
        dates = pd.bdate_range("2023-05-01", periods=4)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 4,
            "raw_close": [10.0, 10.0, 9.0, 9.0],
            "adj_factor": [1.0, 1.0, 10.0 / 9.0, 10.0 / 9.0],
            "adj_close": [10.0, 10.0, 10.0, 10.0],
        })
        event = CorporateActionEvent(
            "D", "AAA", CorporateActionType.CASH_DISTRIBUTION,
            record_date=dates[1].date(), ex_date=dates[2].date(), pay_date=dates[3].date(),
            cash_per_share=1.0, source="TEST", source_hash="d", verification_status="VERIFIED",
            factor_observation_date=dates[2].date(),
        )
        _, audit = adjusted_close_reinvestment_audit(panel, "AAA", [event], dates[0])
        self.assertEqual(audit["status"], "PASSED")

    def test_split_reinvestment_matches_adjusted_close(self):
        dates = pd.bdate_range("2023-06-01", periods=3)
        panel = pd.DataFrame({
            "date": dates, "symbol": ["AAA"] * 3,
            "raw_close": [10.0, 5.0, 5.0], "adj_factor": [1.0, 2.0, 2.0],
            "adj_close": [10.0, 10.0, 10.0],
        })
        event = CorporateActionEvent(
            "S", "AAA", CorporateActionType.SHARE_SPLIT,
            effective_date=dates[1].date(), share_ratio=2.0, rounding_rule="EXACT",
            source="TEST", source_hash="s", verification_status="VERIFIED",
            factor_observation_date=dates[1].date(),
        )
        _, audit = adjusted_close_reinvestment_audit(panel, "AAA", [event], dates[0])
        self.assertEqual(audit["status"], "PASSED")


if __name__ == "__main__":
    unittest.main()
