from __future__ import annotations

from decimal import Decimal, getcontext

import pandas as pd

from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType


getcontext().prec = 28


def _d(value) -> Decimal:
    return Decimal(str(value))


def _decimal_tick(values: pd.Series) -> Decimal:
    places = max(max(-_d(value).as_tuple().exponent, 0) for value in values.dropna())
    return Decimal(1).scaleb(-places)


def adjusted_close_reinvestment_audit(
    panel: pd.DataFrame,
    symbol: str,
    events: list[CorporateActionEvent],
    start_date,
) -> tuple[pd.DataFrame, dict]:
    rows = panel.loc[
        (panel["symbol"].astype(str) == str(symbol))
        & (pd.to_datetime(panel["date"]) >= pd.Timestamp(start_date)),
        ["date", "raw_close", "adj_close", "adj_factor"],
    ].copy()
    rows["date"] = pd.to_datetime(rows["date"])
    rows = rows.sort_values("date").reset_index(drop=True)
    if rows.empty:
        raise ValueError("buy-and-hold audit has no observations")
    shares = Decimal("1")
    applied: set[str] = set()
    values: list[float] = []
    relevant = [event for event in events if event.symbol == str(symbol)]
    for row in rows.itertuples(index=False):
        current = pd.Timestamp(row.date).date()
        for event in relevant:
            if event.event_id in applied:
                continue
            if event.event_type in {
                CorporateActionType.SHARE_SPLIT,
                CorporateActionType.SHARE_MERGE,
                CorporateActionType.UNIT_CONVERSION,
            } and event.factor_observation_date and event.factor_observation_date <= current:
                shares *= _d(event.share_ratio)
                applied.add(event.event_id)
            elif (
                event.event_type is CorporateActionType.CASH_DISTRIBUTION
                and event.ex_date == current
            ):
                distribution = shares * _d(event.cash_per_share)
                shares += distribution / _d(row.raw_close)
                applied.add(event.event_id)
        values.append(float(shares * _d(row.raw_close)))
    rows["reinvested_value"] = values
    rows["reinvested_nav"] = rows["reinvested_value"] / rows["reinvested_value"].iloc[0]
    rows["adjusted_close_nav"] = rows["adj_close"] / rows["adj_close"].iloc[0]
    rows["absolute_difference"] = (rows["reinvested_nav"] - rows["adjusted_close_nav"]).abs()

    price_tick = _decimal_tick(rows["raw_close"])
    factor_tick = _decimal_tick(rows["adj_factor"])
    relevant_count = sum(
        event.event_id in applied for event in relevant
    )
    tolerance = float(
        Decimal("2") * (Decimal(1) + _d(relevant_count))
        * (price_tick / _d(rows.raw_close.iloc[0]) + factor_tick / _d(rows.adj_factor.iloc[0]))
    )
    max_difference = float(rows["absolute_difference"].max())
    audit = {
        "status": "PASSED" if max_difference <= tolerance else "FAILED",
        "symbol": str(symbol),
        "start_date": rows.date.iloc[0].date().isoformat(),
        "end_date": rows.date.iloc[-1].date().isoformat(),
        "events_applied": relevant_count,
        "raw_price_tick": float(price_tick),
        "adj_factor_tick": float(factor_tick),
        "derived_tolerance": tolerance,
        "max_absolute_nav_difference": max_difference,
    }
    return rows, audit
