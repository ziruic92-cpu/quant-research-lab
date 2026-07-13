import unittest

import pandas as pd

from quant_lab.audit.account_gates import AuditViolation, audit_account_outputs
from quant_lab.audit.lookahead import scan_source
from quant_lab.backtest.corporate_actions import validate_event_coverage


class Phase4AFaultInjectionTest(unittest.TestCase):
    def setUp(self):
        self.orders = pd.DataFrame([{
            "order_id": "O1", "eligible_date": "2023-01-03",
        }])
        self.fills = pd.DataFrame([{
            "trade_id": "T1", "order_id": "O1", "date": "2023-01-03", "side": "BUY",
            "price": 10.01, "reference_raw_open": 10.0, "commission": 1.0,
            "exchange_fee": 0.0, "transfer_fee": 0.0, "stamp_duty": 0.0,
            "other_fee": 0.0, "total_fees": 1.0,
        }])
        self.history = pd.DataFrame([{
            "date": "2023-01-03", "cash": 100.0, "receivables": 0.0, "total_asset": 100.0,
        }])
        self.events = pd.DataFrame(columns=[
            "date", "event_id", "event_type", "step", "old_shares", "new_shares"
        ])

    def assert_gate_fails(self, *, orders=None, fills=None, history=None, events=None, benchmark=None):
        with self.assertRaises(AuditViolation):
            audit_account_outputs(
                self.orders if orders is None else orders,
                self.fills if fills is None else fills,
                self.history if history is None else history,
                self.events if events is None else events,
                benchmark,
            )

    def test_01_wrong_execution_timing_is_caught(self):
        fills = self.fills.copy()
        fills.loc[0, "date"] = "2023-01-04"
        self.assert_gate_fails(fills=fills)

    def test_02_missing_commission_is_caught(self):
        fills = self.fills.copy()
        fills.loc[0, "commission"] = 0.0
        self.assert_gate_fails(fills=fills)

    def test_03_favorable_slippage_is_caught(self):
        fills = self.fills.copy()
        fills.loc[0, "price"] = 9.99
        self.assert_gate_fails(fills=fills)

    def test_04_next_open_leak_is_caught(self):
        findings = scan_source("def f(frame):\n    return frame['next_open_available']\n", "injected.py")
        self.assertTrue(findings)

    def test_05_missing_corporate_action_is_caught(self):
        panel = pd.DataFrame({
            "date": pd.to_datetime(["2023-01-02", "2023-01-03"]),
            "symbol": ["AAA", "AAA"], "adj_factor": [1.0, 2.0],
        })
        with self.assertRaisesRegex(ValueError, "unclassified"):
            validate_event_coverage(panel, [])

    def test_06_cash_dividend_disguised_as_shares_is_caught(self):
        events = pd.DataFrame([{
            "date": "2023-01-03", "event_id": "D1", "event_type": "CASH_DISTRIBUTION",
            "step": "EX", "old_shares": 100, "new_shares": 110,
        }])
        self.assert_gate_fails(events=events)

    def test_07_negative_cash_is_caught(self):
        history = self.history.copy()
        history.loc[0, "cash"] = -0.01
        self.assert_gate_fails(history=history)

    def test_08_benchmark_misalignment_is_caught(self):
        benchmark = pd.DataFrame({"date": ["2023-01-04"], "benchmark_nav": [1.0]})
        self.assert_gate_fails(benchmark=benchmark)

    def test_09_duplicate_receivable_is_caught(self):
        events = pd.DataFrame([
            {"date": "2023-01-03", "event_id": "D1", "event_type": "CASH_DISTRIBUTION", "step": "EX", "old_shares": 100, "new_shares": 100},
            {"date": "2023-01-03", "event_id": "D1", "event_type": "CASH_DISTRIBUTION", "step": "EX", "old_shares": 100, "new_shares": 100},
        ])
        self.assert_gate_fails(events=events)

    def test_10_receivable_used_before_ex_is_caught(self):
        events = pd.DataFrame([{
            "date": "2023-01-02", "event_id": "D1", "event_type": "CASH_DISTRIBUTION",
            "step": "PAY", "old_shares": 100, "new_shares": 100,
        }])
        self.assert_gate_fails(events=events)


if __name__ == "__main__":
    unittest.main()
