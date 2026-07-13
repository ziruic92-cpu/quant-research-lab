from __future__ import annotations

import numpy as np
import pandas as pd


def neutralize_by_date(
    panel: pd.DataFrame,
    factor_col: str,
    exposure_cols: list[str],
    name: str | None = None,
    add_intercept: bool = True,
    min_periods: int = 10,
) -> pd.DataFrame:
    """Neutralize a factor against exposures within each date using OLS residuals.

    This is an educational cross-sectional neutralization helper, not a complete
    Barra-style risk model. Dates with insufficient valid rows return NaN.
    """

    if not exposure_cols:
        raise ValueError("exposure_cols must not be empty")
    required = ["date", factor_col, *exposure_cols]
    missing = [col for col in required if col not in panel.columns]
    if missing:
        raise ValueError(f"missing required columns: {missing}")

    out = panel.copy()
    out_name = name or f"{factor_col}_neutral"
    out[out_name] = np.nan

    for _, idx in out.groupby("date", sort=False).groups.items():
        group = out.loc[idx, [factor_col, *exposure_cols]].dropna()
        if len(group) < min_periods:
            continue
        y = group[factor_col].to_numpy(dtype=float)
        x = group[exposure_cols].to_numpy(dtype=float)
        if add_intercept:
            x = np.column_stack([np.ones(len(group)), x])
        try:
            beta, *_ = np.linalg.lstsq(x, y, rcond=None)
        except np.linalg.LinAlgError:
            continue
        residual = y - x @ beta
        out.loc[group.index, out_name] = residual
    return out
