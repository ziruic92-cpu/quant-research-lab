import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from quant_lab.risk.metrics import conditional_value_at_risk, information_ratio, value_at_risk
from quant_lab.utils.config import load_config


class RiskUtilsTest(unittest.TestCase):
    def test_risk_metrics(self):
        returns = pd.Series([0.01, -0.02, 0.03, -0.01, 0.00])
        benchmark = pd.Series([0.00, -0.01, 0.02, -0.01, 0.01])
        self.assertLessEqual(value_at_risk(returns), 0.0)
        self.assertLessEqual(conditional_value_at_risk(returns), value_at_risk(returns))
        self.assertIsInstance(information_ratio(returns, benchmark), float)

    def test_load_config_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"x": 1}), encoding="utf-8")
            self.assertEqual(load_config(path)["x"], 1)


if __name__ == "__main__":
    unittest.main()
