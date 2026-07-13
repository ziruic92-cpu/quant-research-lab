from __future__ import annotations

import math

import pandas as pd


def factor_diagnostics(
    eligibility: pd.DataFrame,
    rebalance_dates: list[pd.Timestamp],
    *,
    top_n: int,
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Evaluate next-rebalance adjusted returns without feeding labels into strategy construction."""

    rows = []
    indexed = eligibility.set_index(["date", "symbol"])
    for current, following in zip(rebalance_dates, rebalance_dates[1:]):
        current_rows = eligibility.loc[(eligibility["date"] == current) & eligibility["eligible"]].copy()
        values = []
        for row in current_rows.itertuples(index=False):
            key = (pd.Timestamp(following), str(row.symbol))
            if key not in indexed.index:
                continue
            next_close = float(indexed.loc[key, "adj_close"])
            values.append({"symbol": row.symbol, "factor": row.momentum_60_5,
                           "forward_return": next_close / float(row.adj_close) - 1.0})
        frame = pd.DataFrame(values)
        if len(frame) >= 2:
            ic = float(frame["factor"].corr(frame["forward_return"], method="spearman"))
            ordered = frame.sort_values(["factor", "symbol"], ascending=[False, True])
            width = min(top_n, max(len(ordered) // 2, 1))
            spread = float(ordered.head(width)["forward_return"].mean() - ordered.tail(width)["forward_return"].mean())
        else:
            ic, spread = float("nan"), float("nan")
        rows.append({"date": current, "next_rebalance_date": following, "rank_ic": ic,
                     "top_minus_bottom_forward_return": spread, "eligible_count": len(frame)})
    result = pd.DataFrame(rows)
    series = result["rank_ic"].dropna() if not result.empty else pd.Series(dtype=float)
    mean = float(series.mean()) if len(series) else float("nan")
    std = float(series.std(ddof=1)) if len(series) > 1 else float("nan")
    summary = {
        "rank_ic_mean": mean,
        "rank_ic_std": std,
        "ic_information_ratio": mean / std if std and not math.isnan(std) else float("nan"),
        "positive_ic_ratio": float((series > 0).mean()) if len(series) else float("nan"),
        "mean_cross_sectional_coverage": float(result["eligible_count"].mean()) if len(result) else 0.0,
        "mean_top_minus_bottom_forward_return": float(result["top_minus_bottom_forward_return"].mean()) if len(result) else float("nan"),
        "period_count": int(len(result)),
    }
    return result, summary
