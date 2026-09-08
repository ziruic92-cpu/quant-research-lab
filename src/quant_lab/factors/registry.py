"""Small, explicit extension point for daily point-in-time factors."""
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from quant_lab.factors.technical import add_momentum_factor, add_reversal_factor


@dataclass(frozen=True)
class FactorSpec:
    name: str
    required_fields: tuple[str, ...]
    compute: Callable
    lookback_parameter: str = 'lookback'
    available_at: str = 't_close'


FACTORS: dict[str, FactorSpec] = {}


def register_factor(spec: FactorSpec):
    if spec.name in FACTORS:
        raise ValueError('duplicate factor name')
    FACTORS[spec.name] = spec


def compute_factor(panel: pd.DataFrame, name: str, parameters: dict) -> pd.DataFrame:
    spec = FACTORS[name]
    if not set(('date', 'symbol') + spec.required_fields).issubset(panel.columns):
        raise ValueError('factor required fields missing')
    if panel.duplicated(['date', 'symbol']).any():
        raise ValueError('duplicate factor panel keys')
    out = panel.sort_values(['symbol', 'date']).reset_index(drop=True).copy()
    result = spec.compute(out.copy(), **parameters, name=name)
    if len(result) != len(out) or not result[['date', 'symbol']].equals(out[['date', 'symbol']]):
        raise ValueError('factor changed panel keys or ordering')
    if np.isinf(pd.to_numeric(result[name], errors='raise')).any():
        raise ValueError('infinite factor values')
    return result


register_factor(FactorSpec('momentum', ('adj_close',), add_momentum_factor))
register_factor(FactorSpec('reversal', ('adj_close',), add_reversal_factor))
