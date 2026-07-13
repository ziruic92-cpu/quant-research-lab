from __future__ import annotations

import pandas as pd

from quant_lab.strategies.base import TargetPortfolio


def rank_and_build_targets(
    eligibility: pd.DataFrame,
    rebalance_dates: list[pd.Timestamp],
    *,
    top_n: int,
) -> tuple[pd.DataFrame, pd.DataFrame, list[TargetPortfolio]]:
    """Rank eligible ETFs deterministically and preserve empty slots as cash."""

    if top_n <= 0:
        raise ValueError("top_n must be positive")
    ranking_rows, weight_rows, targets = [], [], []
    slot_weight = 1.0 / top_n
    symbols = sorted(eligibility["symbol"].astype(str).unique())
    for date in rebalance_dates:
        day = eligibility.loc[(eligibility["date"] == pd.Timestamp(date)) & eligibility["eligible"]].copy()
        day = day.sort_values(["momentum_60_5", "symbol"], ascending=[False, True]).reset_index(drop=True)
        day["rank"] = range(1, len(day) + 1)
        selected = day.head(top_n)
        for row in day.itertuples(index=False):
            ranking_rows.append({
                "date": pd.Timestamp(date), "symbol": row.symbol, "momentum_60_5": row.momentum_60_5,
                "rank": row.rank, "selected": row.rank <= top_n,
            })
        weights = {symbol: (slot_weight if symbol in set(selected["symbol"]) else 0.0) for symbol in symbols}
        targets.append(TargetPortfolio(pd.Timestamp(date), weights))
        for symbol, weight in weights.items():
            weight_rows.append({"date": pd.Timestamp(date), "symbol": symbol, "target_weight": weight})
    return pd.DataFrame(ranking_rows), pd.DataFrame(weight_rows), targets
