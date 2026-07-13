from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, getcontext

import pandas as pd


getcontext().prec = 28


def _d(value) -> Decimal:
    return Decimal(str(value))


@dataclass(frozen=True)
class ReferenceLedgerResult:
    history: pd.DataFrame
    positions: pd.DataFrame
    fees: pd.DataFrame


def replay_reference_ledger(
    initial_cash: float,
    fills: pd.DataFrame,
    event_log: pd.DataFrame,
    raw_close_panel: pd.DataFrame,
) -> ReferenceLedgerResult:
    """Replay account state without importing the production portfolio or metrics code."""

    panel = raw_close_panel[["date", "symbol", "raw_close"]].copy()
    panel["date"] = pd.to_datetime(panel["date"])
    panel["symbol"] = panel["symbol"].astype(str)
    if panel.duplicated(["date", "symbol"]).any():
        raise ValueError("reference ledger received duplicate close keys")
    fill_rows = fills.copy()
    if not fill_rows.empty:
        fill_rows["date"] = pd.to_datetime(fill_rows["date"])
    events = event_log.copy()
    if not events.empty:
        events["date"] = pd.to_datetime(events["date"])
    else:
        events = pd.DataFrame(columns=[
            "date", "event_id", "symbol", "step", "old_shares", "new_shares", "cash_amount"
        ])

    cash = _d(initial_cash)
    positions: dict[str, int] = {}
    receivables: dict[str, Decimal] = {}
    last_close: dict[str, Decimal] = {}
    history_rows: list[dict] = []
    position_rows: list[dict] = []
    fee_rows: list[dict] = []

    for current_date in sorted(panel["date"].unique()):
        current_date = pd.Timestamp(current_date)
        daily_events = events.loc[events["date"] == current_date] if not events.empty else events
        for step in ("EFFECTIVE", "EX", "PAY"):
            for event in daily_events.loc[daily_events["step"] == step].to_dict("records"):
                event_id = str(event["event_id"])
                symbol = str(event["symbol"])
                if step == "EFFECTIVE":
                    positions[symbol] = int(event["new_shares"])
                elif step == "EX":
                    if event_id in receivables:
                        raise ValueError(f"duplicate reference receivable: {event_id}")
                    receivables[event_id] = _d(event["cash_amount"])
                else:
                    if event_id not in receivables:
                        raise ValueError(f"reference pay before receivable: {event_id}")
                    cash += receivables.pop(event_id)

        if not fill_rows.empty:
            for fill in fill_rows.loc[fill_rows["date"] == current_date].to_dict("records"):
                symbol = str(fill["symbol"])
                quantity = int(fill["quantity"])
                notional = _d(fill["price"]) * _d(quantity)
                fees = sum(
                    (_d(fill.get(name, 0.0)) for name in (
                        "commission", "exchange_fee", "transfer_fee", "stamp_duty", "other_fee"
                    )),
                    Decimal("0"),
                )
                if fill["side"] == "BUY":
                    if cash - notional - fees < 0:
                        raise ValueError("reference ledger negative cash")
                    cash -= notional + fees
                    positions[symbol] = positions.get(symbol, 0) + quantity
                elif fill["side"] == "SELL":
                    if positions.get(symbol, 0) < quantity:
                        raise ValueError("reference ledger negative position")
                    positions[symbol] = positions.get(symbol, 0) - quantity
                    cash += notional - fees
                else:
                    raise ValueError(f"unknown fill side: {fill['side']}")
                fee_rows.append({
                    "trade_id": fill["trade_id"], "date": current_date,
                    "total_fees": float(fees),
                })

        for event in daily_events.loc[daily_events["step"] == "RECORD"].to_dict("records"):
            symbol = str(event["symbol"])
            if positions.get(symbol, 0) != int(event["old_shares"]):
                raise ValueError(f"record-date entitlement mismatch: {event['event_id']}")

        today = panel.loc[panel["date"] == current_date]
        last_close.update({str(row.symbol): _d(row.raw_close) for row in today.itertuples(index=False)})
        market_value = sum(
            (_d(quantity) * last_close[symbol] for symbol, quantity in positions.items() if quantity),
            Decimal("0"),
        )
        receivable_total = sum(receivables.values(), Decimal("0"))
        equity = cash + receivable_total + market_value
        history_rows.append({
            "date": current_date, "cash": float(cash), "receivables": float(receivable_total),
            "market_value": float(market_value), "equity": float(equity),
            "nav": float(equity / _d(initial_cash)),
        })
        for symbol, quantity in sorted(positions.items()):
            position_rows.append({"date": current_date, "symbol": symbol, "shares": quantity})

    return ReferenceLedgerResult(
        history=pd.DataFrame(history_rows),
        positions=pd.DataFrame(position_rows, columns=["date", "symbol", "shares"]),
        fees=pd.DataFrame(fee_rows, columns=["trade_id", "date", "total_fees"]),
    )


def reconcile_ledgers(primary, reference: ReferenceLedgerResult) -> dict:
    primary_history = primary.portfolio_history.copy()
    primary_history["date"] = pd.to_datetime(primary_history["date"])
    merged = primary_history.merge(reference.history, on="date", suffixes=("_primary", "_reference"))
    if len(merged) != len(primary_history) or len(merged) != len(reference.history):
        raise ValueError("ledger date alignment mismatch")
    monetary = {}
    for name in ("cash", "receivables", "market_value"):
        monetary[name] = float((merged[f"{name}_primary"] - merged[f"{name}_reference"]).abs().max())
    equity_diff = float((merged["total_asset"] - merged["equity_reference"]).abs().max())
    nav_diff = float((merged["nav_primary"] - merged["nav_reference"]).abs().max())

    primary_positions = primary.positions_daily[["date", "symbol", "shares"]].copy()
    primary_positions["date"] = pd.to_datetime(primary_positions["date"])
    positions = primary_positions.merge(
        reference.positions, on=["date", "symbol"], how="outer", suffixes=("_primary", "_reference")
    ).fillna(0)
    position_diff = int((positions["shares_primary"] - positions["shares_reference"]).abs().max()) if len(positions) else 0
    status = (
        "PASSED" if position_diff == 0
        and max([*monetary.values(), equity_diff]) <= 0.01
        and nav_diff <= 1e-8 else "FAILED"
    )
    return {
        "status": status,
        "max_position_difference": position_diff,
        "max_cash_difference_cny": monetary["cash"],
        "max_receivable_difference_cny": monetary["receivables"],
        "max_market_value_difference_cny": monetary["market_value"],
        "max_equity_difference_cny": equity_diff,
        "max_nav_difference": nav_diff,
    }
