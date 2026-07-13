from __future__ import annotations

import pandas as pd

from quant_lab.data.schema import REQUIRED_PRICE_COLUMNS


def validate_price_panel(panel: pd.DataFrame, price_col: str = "adj_close") -> pd.DataFrame:
    """Validate the standard price panel used by quant_lab.

    The required schema is one row per date-symbol observation with OHLCV-style
    fields. The function raises ValueError with a specific reason and example
    rows when validation fails.
    """

    if not isinstance(panel, pd.DataFrame):
        raise TypeError("panel must be a pandas DataFrame")
    missing = [col for col in REQUIRED_PRICE_COLUMNS if col not in panel.columns]
    if missing:
        raise ValueError(f"price panel missing required columns: {missing}")
    if price_col not in panel.columns:
        raise ValueError(f"price_col '{price_col}' does not exist in panel")

    if panel.empty:
        return panel

    dates = pd.to_datetime(panel["date"], errors="coerce")
    if dates.isna().any():
        bad = panel.loc[dates.isna(), ["date", "symbol"]].head(5).to_dict("records")
        raise ValueError(f"date contains non-convertible values, examples={bad}")

    if panel["symbol"].isna().any() or (panel["symbol"].astype(str).str.strip() == "").any():
        bad = panel.loc[panel["symbol"].isna() | (panel["symbol"].astype(str).str.strip() == ""), ["date", "symbol"]]
        raise ValueError(f"symbol contains empty values, examples={bad.head(5).to_dict('records')}")

    numeric_cols = ["open", "high", "low", "close", price_col, "volume", "amount"]
    for col in numeric_cols:
        values = pd.to_numeric(panel[col], errors="coerce")
        if values.isna().any():
            bad = panel.loc[values.isna(), ["date", "symbol", col]].head(5).to_dict("records")
            raise ValueError(f"column '{col}' contains non-numeric values, examples={bad}")

    if (pd.to_numeric(panel[price_col]) < 0).any():
        bad = panel.loc[pd.to_numeric(panel[price_col]) < 0, ["date", "symbol", price_col]].head(5)
        raise ValueError(f"price_col '{price_col}' contains negative values, examples={bad.to_dict('records')}")

    ordered_keys = pd.DataFrame({"date": dates, "symbol": panel["symbol"].astype(str)})
    duplicated = ordered_keys.duplicated(["symbol", "date"], keep=False)
    if duplicated.any():
        bad = panel.loc[duplicated, ["date", "symbol"]].head(10).to_dict("records")
        raise ValueError(f"duplicate date-symbol rows found, examples={bad}")

    open_ = pd.to_numeric(panel["open"])
    high = pd.to_numeric(panel["high"])
    low = pd.to_numeric(panel["low"])
    close = pd.to_numeric(panel["close"])
    bad_high = high < pd.concat([open_, close], axis=1).max(axis=1)
    if bad_high.any():
        bad = panel.loc[bad_high, ["date", "symbol", "open", "high", "close"]].head(5).to_dict("records")
        raise ValueError(f"high must be >= max(open, close), examples={bad}")

    bad_low = low > pd.concat([open_, close], axis=1).min(axis=1)
    if bad_low.any():
        bad = panel.loc[bad_low, ["date", "symbol", "open", "low", "close"]].head(5).to_dict("records")
        raise ValueError(f"low must be <= min(open, close), examples={bad}")

    if (pd.to_numeric(panel["volume"]) < 0).any():
        bad = panel.loc[pd.to_numeric(panel["volume"]) < 0, ["date", "symbol", "volume"]].head(5)
        raise ValueError(f"volume contains negative values, examples={bad.to_dict('records')}")
    if (pd.to_numeric(panel["amount"]) < 0).any():
        bad = panel.loc[pd.to_numeric(panel["amount"]) < 0, ["date", "symbol", "amount"]].head(5)
        raise ValueError(f"amount contains negative values, examples={bad.to_dict('records')}")

    return panel
