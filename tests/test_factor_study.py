import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.factors.registry import compute_factor
from quant_lab.research.factor_study import evaluate_factor, run_factor_study


class FactorStudyTest(unittest.TestCase):
    def panel(self):
        rows = []
        for i, d in enumerate(pd.bdate_range('2021-10-01', '2022-03-01')):
            for n, s in enumerate(('AAA', 'BBB', 'CCC')):
                rows.append({'date': d, 'symbol': s, 'adj_close': 100 * (1 + .0002 * (n+1))**i})
        return pd.DataFrame(rows)

    def test_future_edits_do_not_change_features_or_development_labels(self):
        p = self.panel()
        a = evaluate_factor(p, 'momentum', {'lookback': 5, 'skip': 1}, 'development')
        p.loc[p.date >= '2022-01-01', 'adj_close'] *= 900
        b = evaluate_factor(p, 'momentum', {'lookback': 5, 'skip': 1}, 'development')
        for h in ('1', '5', '10', '20'):
            pd.testing.assert_frame_equal(a['horizons'][h]['rank_ic'], b['horizons'][h]['rank_ic'])
        self.assertGreater(a['horizons']['20']['summary']['unavailable_labels'], 0)

    def test_future_row_mutation_causality(self):
        p = self.panel()
        a = compute_factor(p, 'momentum', {'lookback': 5})
        p.loc[p.date > '2021-11-01', 'adj_close'] *= 4
        b = compute_factor(p, 'momentum', {'lookback': 5})
        pd.testing.assert_frame_equal(a.loc[a.date <= '2021-11-01'], b.loc[b.date <= '2021-11-01'])

    def test_missing_sessions_do_not_extend_horizon(self):
        p = self.panel()
        p = p.loc[~((p.symbol == 'AAA') & (p.date == '2021-12-30'))]
        r = evaluate_factor(p, 'momentum', {'lookback': 5}, 'development', horizons=(1,))
        self.assertGreater(r['horizons']['1']['summary']['unavailable_labels'], 3)

    def test_holdout_and_validation_budget(self):
        with self.assertRaisesRegex(ValueError, 'Holdout'):
            evaluate_factor(self.panel(), 'momentum', {}, 'holdout')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_factor_study(self.panel(), 'momentum', {'lookback': 5}, 'validation',
                output_root=root, project_root=root, dataset_hash='synthetic', validation_budget=1)
            with self.assertRaisesRegex(ValueError, 'budget exhausted'):
                run_factor_study(self.panel(), 'momentum', {'lookback': 5}, 'validation',
                    output_root=root, project_root=root, dataset_hash='synthetic', validation_budget=1)

    def test_missing_returns_are_not_forward_filled(self):
        from quant_lab.factors.technical import add_simple_returns
        p = pd.DataFrame({'date': pd.bdate_range('2023-01-02', periods=3), 'symbol': 'AAA',
                          'adj_close': [10., np.nan, 12.]})
        self.assertTrue(add_simple_returns(p).ret_1d.isna().all())


if __name__ == '__main__':
    unittest.main()
