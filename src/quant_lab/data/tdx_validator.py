from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

import pandas as pd

from quant_lab.data.symbols import SymbolMapper


@dataclass(frozen=True)
class TdxValidationConfig:
    sample_size: int
    absolute_tolerance: float | None
    relative_tolerance: float | None
    rounding_policy: str


class TdxQuantETFValidator:
    """Independent TdxQuant comparison; it never supplies primary dataset rows."""

    role = "validator"

    def __init__(self, config: TdxValidationConfig, client: Any | None = None) -> None:
        self.config, self.client = config, client

    def validate(self, primary: pd.DataFrame) -> dict[str, Any]:
        try:
            client = self.client or _TdxClient()
        except Exception as exc:
            return {"status": "NOT_AVAILABLE", "reason": str(exc)}
        if self.config.absolute_tolerance is None or self.config.relative_tolerance is None:
            return {"status": "NOT_AVAILABLE", "reason": "validation tolerances require real calibration"}
        reports = {}
        overall_failed = False
        for symbol, group in primary.groupby("symbol"):
            try:
                raw = client.fetch(str(symbol), "none")
                front = client.fetch(str(symbol), "front")
                report = self._compare(group, raw, front)
            except Exception as exc:
                report = {"status": "NOT_AVAILABLE", "reason": str(exc)}
            reports[str(symbol)] = report
            overall_failed |= report["status"] not in {"PASS", "PASS_WITH_WARNINGS"}
        return {"status": "FAILED" if overall_failed else "PASS", "symbols": reports,
                "primary_rows_unchanged": len(primary)}

    def _compare(self, primary: pd.DataFrame, raw: pd.DataFrame, front: pd.DataFrame) -> dict[str, Any]:
        dates = deterministic_sample_dates(primary, self.config.sample_size)
        p = primary.set_index("date").loc[dates]
        raw = raw.assign(date=pd.to_datetime(raw["date"])).set_index("date")
        front = front.assign(date=pd.to_datetime(front["date"])).set_index("date")
        missing_primary = sorted(set(raw.index).difference(p.index))
        missing_validator = sorted(set(dates).difference(raw.index).union(set(dates).difference(front.index)))
        failures, abs_values, rel_values = [], [], []
        for prefix, validator in [("raw", raw), ("adj", front)]:
            for date in dates:
                if date not in validator.index:
                    continue
                for field in ["open", "high", "low", "close"]:
                    left, right = float(p.loc[date, f"{prefix}_{field}"]), float(validator.loc[date, field])
                    abs_diff = abs(left - right)
                    rel_diff = abs_diff / max(abs(left), 1e-12)
                    abs_values.append(abs_diff); rel_values.append(rel_diff)
                    if abs_diff > self.config.absolute_tolerance and rel_diff > self.config.relative_tolerance:
                        failures.append({"date": date.date().isoformat(), "field": f"{prefix}_{field}",
                                         "abs_diff": abs_diff, "relative_diff": rel_diff})
        status = "FAILED" if failures or missing_validator else "PASS"
        return {"status": status, "sample_dates": [d.date().isoformat() for d in dates],
                "matched_rows": len(dates) - len(missing_validator),
                "missing_in_primary": [d.date().isoformat() for d in missing_primary],
                "missing_in_validator": [d.date().isoformat() for d in missing_validator],
                "max_abs_diff": max(abs_values, default=None), "max_relative_diff": max(rel_values, default=None),
                "mean_abs_diff": sum(abs_values) / len(abs_values) if abs_values else None,
                "failed_fields": sorted({f["field"] for f in failures}), "failed_dates": failures}


def deterministic_sample_dates(panel: pd.DataFrame, sample_size: int) -> list[pd.Timestamp]:
    dates = sorted(pd.to_datetime(panel["date"]).unique())
    if len(dates) <= sample_size:
        return [pd.Timestamp(d) for d in dates]
    middle = dates[1:-1]
    ranked = sorted(middle, key=lambda d: hashlib.sha256(str(d).encode()).hexdigest())
    return sorted([pd.Timestamp(dates[0]), pd.Timestamp(dates[-1])] +
                  [pd.Timestamp(d) for d in ranked[: sample_size - 2]])


class _TdxClient:
    def __init__(self) -> None:
        try:
            from tqcenter import tq
        except ImportError as exc:
            raise RuntimeError("TdxQuant tqcenter is not installed") from exc
        self.tq = tq
        result = tq.initialize(__file__)
        if isinstance(result, dict) and str(result.get("ErrorId", "0")) != "0":
            raise RuntimeError(f"TdxQuant initialization failed: {result.get('Msg')}")

    def fetch(self, symbol: str, dividend_type: str) -> pd.DataFrame:
        code = SymbolMapper.to_tdxquant(symbol)
        values = self.tq.get_market_data(field_list=["Open", "High", "Low", "Close"], stock_list=[code],
                                         start_time="20240101", end_time="20240331", count=-1,
                                         dividend_type=dividend_type, period="1d", fill_data=False)
        rows = {}
        for field in ["Open", "High", "Low", "Close"]:
            series = values[field]
            if code in series.columns:
                series = series[code]
            elif code in series.index:
                series = series.loc[code]
            rows[field.lower()] = series
        frame = pd.DataFrame(rows)
        frame["date"] = pd.to_datetime(frame.index)
        return frame.reset_index(drop=True)
