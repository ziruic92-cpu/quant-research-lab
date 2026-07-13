from __future__ import annotations

import pandas as pd


def weekly_last_trading_dates(dates) -> list[pd.Timestamp]:
    """Return the final observed trading session in each Monday-Sunday week."""

    values = pd.Series(pd.to_datetime(pd.Index(dates).unique())).sort_values()
    if values.empty:
        return []
    return [pd.Timestamp(value) for value in values.groupby(values.dt.to_period("W-SUN")).max().tolist()]
