from __future__ import annotations

from typing import Any

import pandas as pd

from quant_lab.data.schema import REQUIRED_PRICE_COLUMNS
from quant_lab.data.validation import validate_price_panel


def make_price_panel_quality_report(panel: pd.DataFrame) -> dict[str, Any]:
    """Return machine-readable coverage and integrity diagnostics."""

    validate_price_panel(panel)
    if panel.empty:
        return {
            "rows": 0,
            "symbols": 0,
            "dates": 0,
            "date_min": None,
            "date_max": None,
            "duplicate_keys": 0,
            "missing_by_column": {column: 0 for column in REQUIRED_PRICE_COLUMNS},
            "rows_by_symbol": {},
            "date_coverage": {"min_names": 0, "median_names": 0.0, "max_names": 0},
        }

    dates = pd.to_datetime(panel["date"])
    rows_by_symbol = panel.groupby("symbol", sort=True).size()
    names_by_date = panel.groupby("date", sort=True)["symbol"].nunique()
    return {
        "rows": int(len(panel)),
        "symbols": int(panel["symbol"].nunique()),
        "dates": int(dates.nunique()),
        "date_min": dates.min().date().isoformat(),
        "date_max": dates.max().date().isoformat(),
        "duplicate_keys": int(panel.duplicated(["date", "symbol"]).sum()),
        "missing_by_column": {column: int(panel[column].isna().sum()) for column in REQUIRED_PRICE_COLUMNS},
        "rows_by_symbol": {str(symbol): int(count) for symbol, count in rows_by_symbol.items()},
        "date_coverage": {
            "min_names": int(names_by_date.min()),
            "median_names": float(names_by_date.median()),
            "max_names": int(names_by_date.max()),
        },
    }
