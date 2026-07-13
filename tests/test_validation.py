import unittest

from quant_lab.data.synthetic import make_price_panel
from quant_lab.data.validation import validate_price_panel


class ValidationTest(unittest.TestCase):
    def test_valid_synthetic_panel_passes(self):
        panel = make_price_panel(symbols=["AAA", "BBB"], periods=20, seed=3)
        validated = validate_price_panel(panel)
        self.assertEqual(len(validated), len(panel))

    def test_duplicate_date_symbol_fails(self):
        panel = make_price_panel(symbols=["AAA"], periods=5, seed=3)
        broken = panel.iloc[[0, 0]].copy()
        with self.assertRaises(ValueError):
            validate_price_panel(broken)


if __name__ == "__main__":
    unittest.main()
