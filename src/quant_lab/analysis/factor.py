from __future__ import annotations

import pandas as pd

from quant_lab.analysis.ic import daily_information_coefficient, information_coefficient_summary


def add_forward_return_label(
    panel: pd.DataFrame,
    horizon: int = 5,
    price_col: str = "adj_close",
    name: str | None = None,
) -> pd.DataFrame:
    """Add future return labels by symbol.

    Formula: fwd_ret_h[t] = price[t+h] / price[t] - 1. This is a label for
    evaluation or training, not a tradable signal.
    """

    if horizon <= 0:
        raise ValueError("horizon must be positive")
    label_name = name or f"fwd_ret_{horizon}d"

    out = panel.sort_values(["symbol", "date"]).copy()
    grouped = out.groupby("symbol", sort=False)[price_col]
    out[label_name] = grouped.shift(-horizon) / out[price_col] - 1
    return out


def add_forward_return_labels(
    panel: pd.DataFrame,
    horizons: tuple[int, ...] = (1, 5, 10, 20),
    price_col: str = "adj_close",
) -> pd.DataFrame:
    """Add multiple future return label columns."""

    out = panel.copy()
    for horizon in horizons:
        out = add_forward_return_label(out, horizon=horizon, price_col=price_col)
    return out


def summarize_ic(ic: pd.DataFrame) -> dict[str, float]:
    """Backward-compatible alias for information_coefficient_summary."""

    return information_coefficient_summary(ic)
