from __future__ import annotations

import numpy as np
import pandas as pd


def _require_columns(panel: pd.DataFrame, columns: list[str]) -> None:
    missing = [col for col in columns if col not in panel.columns]
    if missing:
        raise ValueError(f"missing required columns: {missing}")


def add_simple_returns(panel: pd.DataFrame, price_col: str = "adj_close") -> pd.DataFrame:
    """Add one-period simple returns by symbol.

    Formula: ret_1d[t] = price[t] / price[t-1] - 1. The first row per symbol is NaN.
    """

    _require_columns(panel, ["date", "symbol", price_col])
    out = panel.sort_values(["symbol", "date"]).copy()
    out["ret_1d"] = out.groupby("symbol", sort=False)[price_col].pct_change(fill_method=None)
    return out


def add_log_returns(
    panel: pd.DataFrame,
    price_col: str = "adj_close",
    name: str = "log_ret_1d",
) -> pd.DataFrame:
    """Add one-period log returns by symbol."""

    _require_columns(panel, ["date", "symbol", price_col])
    out = panel.sort_values(["symbol", "date"]).copy()
    grouped = out.groupby("symbol", sort=False)[price_col]
    out[name] = np.log(grouped.transform(lambda s: s / s.shift(1)))
    return out


def add_momentum_factor(
    panel: pd.DataFrame,
    lookback: int = 20,
    skip: int = 1,
    price_col: str = "adj_close",
    name: str | None = None,
) -> pd.DataFrame:
    """Add a trailing momentum factor using only past prices.

    For signal date t, the default uses price[t-1] / price[t-21] - 1. The
    one-day skip avoids using the same close that may be traded at signal time.
    """

    _require_columns(panel, ["date", "symbol", price_col])
    if lookback <= 0:
        raise ValueError("lookback must be positive")
    if skip < 0:
        raise ValueError("skip must be non-negative")

    out = panel.sort_values(["symbol", "date"]).copy()
    factor_name = name or f"mom_{lookback}d"
    grouped = out.groupby("symbol", sort=False)[price_col]
    out[factor_name] = grouped.shift(skip) / grouped.shift(lookback + skip) - 1
    return out


def add_reversal_factor(
    panel: pd.DataFrame,
    lookback: int = 5,
    skip: int = 1,
    price_col: str = "adj_close",
    name: str | None = None,
) -> pd.DataFrame:
    """Add a short-term reversal factor.

    Formula: rev_Nd[t] = - (price[t-skip] / price[t-lookback-skip] - 1).
    It is the negative of trailing return, using only past prices.
    """

    factor_name = name or f"rev_{lookback}d"
    out = add_momentum_factor(panel, lookback=lookback, skip=skip, price_col=price_col, name=factor_name)
    out[factor_name] = -out[factor_name]
    return out


def add_volatility_factor(
    panel: pd.DataFrame,
    lookback: int = 20,
    return_col: str = "ret_1d",
    name: str | None = None,
) -> pd.DataFrame:
    """Add trailing realized volatility by symbol.

    Uses rolling standard deviation of return_col over lookback rows. If return_col
    is missing and equals ret_1d, simple returns are created first.
    """

    if lookback <= 1:
        raise ValueError("lookback must be greater than 1")
    out = panel.copy()
    if return_col not in out.columns and return_col == "ret_1d":
        out = add_simple_returns(out)
    _require_columns(out, ["date", "symbol", return_col])
    out = out.sort_values(["symbol", "date"]).copy()
    factor_name = name or f"vol_{lookback}d"
    out[factor_name] = (
        out.groupby("symbol", sort=False)[return_col]
        .rolling(lookback, min_periods=lookback)
        .std()
        .reset_index(level=0, drop=True)
    )
    return out


def add_volume_momentum_factor(
    panel: pd.DataFrame,
    lookback: int = 20,
    skip: int = 1,
    volume_col: str = "volume",
    name: str | None = None,
) -> pd.DataFrame:
    """Add trailing volume momentum using past volume only."""

    _require_columns(panel, ["date", "symbol", volume_col])
    if lookback <= 0:
        raise ValueError("lookback must be positive")
    if skip < 0:
        raise ValueError("skip must be non-negative")
    out = panel.sort_values(["symbol", "date"]).copy()
    factor_name = name or f"vol_mom_{lookback}d"
    grouped = out.groupby("symbol", sort=False)[volume_col]
    trailing_mean = grouped.transform(lambda s: s.shift(skip).rolling(lookback, min_periods=lookback).mean())
    base = grouped.transform(lambda s: s.shift(lookback + skip).rolling(lookback, min_periods=lookback).mean())
    out[factor_name] = trailing_mean / base - 1
    return out


def add_moving_average_ratio(
    panel: pd.DataFrame,
    short_window: int = 5,
    long_window: int = 20,
    price_col: str = "adj_close",
    name: str | None = None,
) -> pd.DataFrame:
    """Add short/long moving-average ratio by symbol using past prices."""

    _require_columns(panel, ["date", "symbol", price_col])
    if short_window <= 0 or long_window <= 0:
        raise ValueError("moving-average windows must be positive")
    if short_window >= long_window:
        raise ValueError("short_window must be smaller than long_window")
    out = panel.sort_values(["symbol", "date"]).copy()
    factor_name = name or f"ma_ratio_{short_window}_{long_window}"
    grouped = out.groupby("symbol", sort=False)[price_col]
    short_ma = grouped.transform(lambda s: s.shift(1).rolling(short_window, min_periods=short_window).mean())
    long_ma = grouped.transform(lambda s: s.shift(1).rolling(long_window, min_periods=long_window).mean())
    out[factor_name] = short_ma / long_ma - 1
    return out


def add_rsi_factor(
    panel: pd.DataFrame,
    lookback: int = 14,
    price_col: str = "adj_close",
    name: str | None = None,
) -> pd.DataFrame:
    """Add a trailing RSI factor by symbol.

    RSI is computed from past one-period price changes. Values are in [0, 100]
    when enough history exists.
    """

    _require_columns(panel, ["date", "symbol", price_col])
    if lookback <= 1:
        raise ValueError("lookback must be greater than 1")
    out = panel.sort_values(["symbol", "date"]).copy()
    factor_name = name or f"rsi_{lookback}d"

    def rsi(series: pd.Series) -> pd.Series:
        delta = series.diff()
        gain = delta.clip(lower=0).shift(1).rolling(lookback, min_periods=lookback).mean()
        loss = (-delta.clip(upper=0)).shift(1).rolling(lookback, min_periods=lookback).mean()
        rs = gain / loss.replace(0, np.nan)
        result = 100 - 100 / (1 + rs)
        result = result.mask((loss == 0) & (gain > 0), 100.0)
        result = result.mask((loss == 0) & (gain == 0), 50.0)
        return result

    out[factor_name] = out.groupby("symbol", sort=False)[price_col].transform(rsi)
    return out
