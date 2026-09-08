from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path

import pandas as pd


class CorporateActionType(str, Enum):
    CASH_DISTRIBUTION = "CASH_DISTRIBUTION"
    SHARE_SPLIT = "SHARE_SPLIT"
    SHARE_MERGE = "SHARE_MERGE"
    UNIT_CONVERSION = "UNIT_CONVERSION"
    OTHER = "OTHER"
    UNRESOLVED = "UNRESOLVED"


def _as_date(value: str | date | None) -> date | None:
    if value in (None, ""):
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value))


@dataclass(frozen=True)
class CorporateActionEvent:
    event_id: str
    symbol: str
    event_type: CorporateActionType
    record_date: date | None = None
    ex_date: date | None = None
    effective_date: date | None = None
    pay_date: date | None = None
    cash_per_share: float | None = None
    share_ratio: float | None = None
    rounding_rule: str = "EXACT"
    source: str = ""
    source_hash: str = ""
    verification_status: str = "UNVERIFIED"
    factor_observation_date: date | None = None

    def __post_init__(self) -> None:
        if not self.event_id or not self.symbol:
            raise ValueError("corporate action event_id and symbol are required")
        if self.event_type is CorporateActionType.UNRESOLVED:
            return
        if self.verification_status != "VERIFIED":
            raise ValueError(f"corporate action must be VERIFIED: {self.event_id}")
        if self.event_type is CorporateActionType.CASH_DISTRIBUTION:
            if not all((self.record_date, self.ex_date, self.pay_date)):
                raise ValueError("cash distribution requires record, ex, and pay dates")
            if self.cash_per_share is None or not math.isfinite(self.cash_per_share) or self.cash_per_share < 0:
                raise ValueError("cash distribution requires non-negative cash_per_share")
            if not self.record_date < self.ex_date <= self.pay_date:
                raise ValueError("cash distribution requires record < ex <= pay")
        if self.event_type in {
            CorporateActionType.SHARE_SPLIT,
            CorporateActionType.SHARE_MERGE,
            CorporateActionType.UNIT_CONVERSION,
        }:
            if (
                self.effective_date is None
                or self.factor_observation_date is None
                or self.share_ratio is None
                or not math.isfinite(self.share_ratio)
                or self.share_ratio <= 0
            ):
                raise ValueError(
                    "share event requires effective_date, factor_observation_date, and positive share_ratio"
                )
            if self.factor_observation_date < self.effective_date:
                raise ValueError("share-event factor_observation_date cannot precede effective_date")
            if self.rounding_rule not in {"EXACT", "ROUND", "CEIL", "FLOOR"}:
                raise ValueError("unsupported corporate-action rounding rule")

    @classmethod
    def from_dict(cls, payload: dict) -> "CorporateActionEvent":
        values = dict(payload)
        values["event_type"] = CorporateActionType(values["event_type"])
        for field in ("record_date", "ex_date", "effective_date", "pay_date", "factor_observation_date"):
            values[field] = _as_date(values.get(field))
        return cls(**values)

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "symbol": self.symbol,
            "event_type": self.event_type.value,
            "record_date": self.record_date.isoformat() if self.record_date else None,
            "ex_date": self.ex_date.isoformat() if self.ex_date else None,
            "effective_date": self.effective_date.isoformat() if self.effective_date else None,
            "pay_date": self.pay_date.isoformat() if self.pay_date else None,
            "cash_per_share": self.cash_per_share,
            "share_ratio": self.share_ratio,
            "rounding_rule": self.rounding_rule,
            "source": self.source,
            "source_hash": self.source_hash,
            "verification_status": self.verification_status,
            "factor_observation_date": self.factor_observation_date.isoformat() if self.factor_observation_date else None,
        }


def load_event_book(path: str | Path) -> list[CorporateActionEvent]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = payload["events"] if isinstance(payload, dict) else payload
    events = [CorporateActionEvent.from_dict(row) for row in rows]
    ids = [event.event_id for event in events]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate corporate-action execution: repeated event_id")
    return events


def adjusted_quantity(quantity: int, ratio: float, rounding_rule: str) -> int:
    raw = quantity * ratio
    if rounding_rule == "CEIL":
        return int(math.ceil(raw - 1e-12))
    if rounding_rule == "FLOOR":
        return int(math.floor(raw + 1e-12))
    if rounding_rule == "ROUND":
        return int(round(raw))
    rounded = int(round(raw))
    if abs(raw - rounded) > 1e-9:
        raise ValueError(f"non-integral exact corporate-action quantity: {raw}")
    return rounded


def validate_event_coverage(panel: pd.DataFrame, events: list[CorporateActionEvent]) -> None:
    ids = [e.event_id for e in events]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate corporate-action execution: repeated event_id")
    if "adj_factor" not in panel.columns:
        raise ValueError("adj_factor is required to audit corporate-action coverage")
    ordered = panel.sort_values(["symbol", "date"]).copy()
    ordered["previous_factor"] = ordered.groupby("symbol")["adj_factor"].shift(1)
    changed = ordered.loc[
        ordered["previous_factor"].notna()
        & ((ordered["adj_factor"] - ordered["previous_factor"]).abs() > 1e-12),
        ["symbol", "date"],
    ]
    covered = {
        (event.symbol, pd.Timestamp(event.factor_observation_date))
        for event in events
        if event.factor_observation_date is not None and event.event_type not in {
            CorporateActionType.UNRESOLVED, CorporateActionType.OTHER
        }
    }
    missing = [
        {"symbol": str(row.symbol), "date": pd.Timestamp(row.date).date().isoformat()}
        for row in changed.itertuples(index=False)
        if (str(row.symbol), pd.Timestamp(row.date)) not in covered
    ]
    if missing:
        raise ValueError(f"unclassified adj_factor changes: {missing}")
