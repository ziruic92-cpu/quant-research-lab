from __future__ import annotations

import pandas as pd


class AuditViolation(ValueError):
    pass


def audit_account_outputs(
    orders: pd.DataFrame,
    fills: pd.DataFrame,
    history: pd.DataFrame,
    event_log: pd.DataFrame,
    benchmark: pd.DataFrame | None = None,
) -> None:
    if not history.empty and (history[["cash", "receivables", "total_asset"]].astype(float) < -1e-9).any().any():
        raise AuditViolation("negative account state")

    if not fills.empty:
        joined = fills.merge(
            orders[["order_id", "eligible_date"]], on="order_id", how="left", validate="many_to_one"
        )
        if joined["eligible_date"].isna().any():
            raise AuditViolation("fill without order eligibility")
        if not (
            pd.to_datetime(joined["date"]).dt.date
            == pd.to_datetime(joined["eligible_date"]).dt.date
        ).all():
            raise AuditViolation("fill timing differs from eligible date")
        components = fills[[
            "commission", "exchange_fee", "transfer_fee", "stamp_duty", "other_fee"
        ]].astype(float).sum(axis=1)
        if ((components - fills["total_fees"].astype(float)).abs() > 1e-8).any():
            raise AuditViolation("fee components do not reconcile")
        wrong_buy = (fills["side"] == "BUY") & (fills["price"] < fills["reference_raw_open"])
        wrong_sell = (fills["side"] == "SELL") & (fills["price"] > fills["reference_raw_open"])
        if (wrong_buy | wrong_sell).any():
            raise AuditViolation("slippage direction is favorable")

    if not event_log.empty:
        if event_log.duplicated(["event_id", "step"]).any():
            raise AuditViolation("duplicate corporate-action step")
        cash_share_change = (
            (event_log["event_type"] == "CASH_DISTRIBUTION")
            & (event_log["old_shares"] != event_log["new_shares"])
        )
        if cash_share_change.any():
            raise AuditViolation("cash dividend changed shares")
        for event_id, group in event_log.loc[
            event_log["event_type"] == "CASH_DISTRIBUTION"
        ].groupby("event_id"):
            steps = group.set_index("step")["date"]
            if "EX" in steps.index and "RECORD" in steps.index:
                if pd.Timestamp(steps["EX"]) < pd.Timestamp(steps["RECORD"]):
                    raise AuditViolation(f"ex date precedes record date: {event_id}")
            if "PAY" in steps.index:
                if "EX" not in steps.index or pd.Timestamp(steps["PAY"]) < pd.Timestamp(steps["EX"]):
                    raise AuditViolation(f"pay date precedes receivable: {event_id}")

    if benchmark is not None:
        left = pd.to_datetime(history["date"])
        right = pd.to_datetime(benchmark["date"])
        if len(left) != len(right) or not left.reset_index(drop=True).equals(right.reset_index(drop=True)):
            raise AuditViolation("benchmark date alignment mismatch")
        if benchmark.drop(columns=["date"]).isna().any().any():
            raise AuditViolation("benchmark contains missing values")
