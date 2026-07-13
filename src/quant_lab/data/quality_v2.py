from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pandas as pd

from quant_lab.data.normalization import PROCESSED_PRICE_COLUMNS
from quant_lab.data.providers.base import MarketDataRequest


class DataQualityError(ValueError):
    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        errors = report.get("errors", [])
        super().__init__(f"processed dataset failed quality gate: {errors[:3]}")


def build_processed_quality_report(
    panel: pd.DataFrame,
    request: MarketDataRequest,
    *,
    dataset_id: str,
    schema_version: str,
    calendar_dates: pd.DatetimeIndex | None,
    calendar_name: str,
    calendar_error: str | None = None,
    calendar_strict: bool = True,
    missing_trading_dates_are_errors: bool = True,
    zero_volume_is_warning: bool = True,
    stages: list[dict[str, Any]] | None = None,
    inherited_warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Collect all structural, numeric, OHLC, and calendar checks without failing early."""
    errors: list[str] = []
    warnings = list(inherited_warnings or [])
    checks: dict[str, Any] = {}
    columns = panel.columns.tolist() if isinstance(panel, pd.DataFrame) else []
    missing_columns = [column for column in PROCESSED_PRICE_COLUMNS if column not in columns]
    checks["required_columns"] = {"passed": not missing_columns, "missing": missing_columns}
    if missing_columns:
        errors.append(f"missing required columns: {missing_columns}")

    if not isinstance(panel, pd.DataFrame):
        errors.append("panel is not a pandas DataFrame")
        panel = pd.DataFrame()

    duplicate_count = 0
    invalid_dates = 0
    empty_symbols = 0
    sorted_ok = False
    if {"date", "symbol"}.issubset(panel.columns):
        dates = pd.to_datetime(panel["date"], errors="coerce")
        invalid_dates = int(dates.isna().sum())
        symbols = panel["symbol"].astype("string")
        empty_symbols = int((symbols.isna() | (symbols.str.strip() == "")).sum())
        duplicate_count = int(pd.DataFrame({"date": dates, "symbol": symbols}).duplicated().sum())
        ordered = panel.assign(_date=dates).sort_values(["_date", "symbol"]).index.tolist()
        sorted_ok = ordered == panel.index.tolist()
        if invalid_dates:
            errors.append(f"date contains {invalid_dates} invalid values")
        if empty_symbols:
            errors.append(f"symbol contains {empty_symbols} empty values")
        if duplicate_count:
            errors.append(f"found {duplicate_count} duplicate date-symbol keys")
        if not sorted_ok:
            errors.append("panel is not sorted by date and symbol")
    checks["structure"] = {
        "invalid_dates": invalid_dates,
        "empty_symbols": empty_symbols,
        "duplicate_keys": duplicate_count,
        "sorted_by_date_symbol": sorted_ok,
    }

    price_columns = [
        "raw_open", "raw_high", "raw_low", "raw_close",
        "adj_open", "adj_high", "adj_low", "adj_close",
    ]
    numeric_columns = price_columns + ["volume", "amount"]
    numeric_checks: dict[str, Any] = {}
    converted: dict[str, pd.Series] = {}
    for column in numeric_columns:
        if column not in panel.columns:
            continue
        values = pd.to_numeric(panel[column], errors="coerce")
        converted[column] = values
        invalid = int(values.isna().sum())
        non_positive = int((values <= 0).sum()) if column in price_columns else 0
        negative = int((values < 0).sum()) if column in {"volume", "amount"} else 0
        numeric_checks[column] = {
            "non_numeric_or_null": invalid,
            "non_positive": non_positive,
            "negative": negative,
        }
        if invalid:
            errors.append(f"{column} contains {invalid} non-numeric or null values")
        if non_positive:
            errors.append(f"{column} contains {non_positive} zero or negative prices")
        if negative:
            errors.append(f"{column} contains {negative} negative values")
    checks["numeric"] = numeric_checks
    if "volume" in converted:
        zero_volume = int((converted["volume"] == 0).sum())
        checks["zero_volume_rows"] = zero_volume
        if zero_volume and zero_volume_is_warning:
            warnings.append(f"volume is zero in {zero_volume} rows")

    ohlc_checks: dict[str, Any] = {}
    for prefix in ("raw", "adj"):
        names = [f"{prefix}_{part}" for part in ("open", "high", "low", "close")]
        if not all(name in converted for name in names):
            continue
        open_, high, low, close = (converted[name] for name in names)
        bad_high = int((high < pd.concat([open_, close], axis=1).max(axis=1)).sum())
        bad_low = int((low > pd.concat([open_, close], axis=1).min(axis=1)).sum())
        inverted = int((high < low).sum())
        ohlc_checks[prefix] = {
            "high_below_open_or_close": bad_high,
            "low_above_open_or_close": bad_low,
            "high_below_low": inverted,
        }
        if bad_high or bad_low or inverted:
            errors.append(
                f"{prefix} OHLC invalid: high={bad_high}, low={bad_low}, inverted={inverted}"
            )
    checks["ohlc"] = ohlc_checks

    calendar_report, symbol_reports = _calendar_coverage(panel, request, calendar_dates)
    calendar_report["provider"] = calendar_name
    calendar_report["error"] = calendar_error
    if calendar_error:
        message = f"trading calendar unavailable: {calendar_error}"
        (errors if calendar_strict else warnings).append(message)
    for symbol, symbol_report in symbol_reports.items():
        if symbol_report["missing_trading_dates"]:
            message = f"{symbol} missing expected trading dates: {symbol_report['missing_trading_dates']}"
            (errors if missing_trading_dates_are_errors else warnings).append(message)
            if not missing_trading_dates_are_errors and not symbol_report["extra_dates"]:
                symbol_report["status"] = "PASS_WITH_WARNINGS"
        if symbol_report["extra_dates"]:
            errors.append(f"{symbol} has dates outside trading calendar: {symbol_report['extra_dates']}")
        warnings.extend(symbol_report.pop("warnings"))
    checks["trading_calendar"] = calendar_report

    status = "FAILED" if errors else ("PASS_WITH_WARNINGS" if warnings else "PASS")
    actual_dates = pd.to_datetime(panel["date"], errors="coerce") if "date" in panel else pd.Series(dtype="datetime64[ns]")
    return {
        "dataset_id": dataset_id,
        "status": status,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "schema_version": schema_version,
        "request": request.to_dict(),
        "symbols": list(request.symbols),
        "requested_date_range": [request.start_date, request.end_date],
        "actual_date_range": [
            actual_dates.min().date().isoformat() if not actual_dates.dropna().empty else None,
            actual_dates.max().date().isoformat() if not actual_dates.dropna().empty else None,
        ],
        "row_count": int(len(panel)),
        "columns": columns,
        "checks": checks,
        "symbol_status": symbol_reports,
        "stages": stages or [],
        "warnings": sorted(set(warnings)),
        "errors": sorted(set(errors)),
    }


def _calendar_coverage(
    panel: pd.DataFrame, request: MarketDataRequest, calendar_dates: pd.DatetimeIndex | None
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    symbols: dict[str, dict[str, Any]] = {}
    all_actual: set[pd.Timestamp] = set()
    all_expected: set[pd.Timestamp] = set()
    calendar = pd.DatetimeIndex([]) if calendar_dates is None else pd.DatetimeIndex(calendar_dates).normalize()
    for symbol in request.symbols:
        subset = panel.loc[panel.get("symbol", pd.Series(dtype=str)).astype(str) == symbol].copy()
        actual = pd.DatetimeIndex(pd.to_datetime(subset.get("date", pd.Series(dtype=object)), errors="coerce").dropna()).normalize().unique()
        warnings: list[str] = []
        if len(actual):
            expected = calendar[(calendar >= actual.min()) & (calendar <= actual.max())]
            expected_before = calendar[
                (calendar >= pd.Timestamp(request.start_date)) & (calendar < actual.min())
            ]
            expected_after = calendar[
                (calendar > actual.max()) & (calendar <= pd.Timestamp(request.end_date))
            ]
            if len(expected_before):
                warnings.append(
                    f"{symbol}: dates before first returned bar are not classified as missing because listing date is unknown"
                )
            if len(expected_after):
                warnings.append(
                    f"{symbol}: dates after last returned bar are not classified as missing because termination status is unknown"
                )
        else:
            expected = calendar
        missing = expected.difference(actual)
        extra = actual.difference(calendar) if calendar_dates is not None else pd.DatetimeIndex([])
        all_actual.update(actual)
        all_expected.update(expected)
        duplicate_count = int(subset.duplicated(["date", "symbol"]).sum()) if {"date", "symbol"}.issubset(subset.columns) else 0
        null_count = int(subset.isna().sum().sum())
        symbol_status = "FAILED" if len(missing) or len(extra) or not len(actual) else (
            "PASS_WITH_WARNINGS" if warnings else "PASS"
        )
        symbols[symbol] = {
            "status": symbol_status,
            "requested_range": [request.start_date, request.end_date],
            "actual_range": [
                actual.min().date().isoformat() if len(actual) else None,
                actual.max().date().isoformat() if len(actual) else None,
            ],
            "row_count": int(len(subset)),
            "expected_trading_dates": int(len(expected)),
            "actual_trading_dates": int(len(actual)),
            "missing_trading_dates": [value.date().isoformat() for value in missing],
            "extra_dates": [value.date().isoformat() for value in extra],
            "coverage_ratio": float((len(expected) - len(missing)) / len(expected)) if len(expected) else None,
            "duplicate_count": duplicate_count,
            "null_count": null_count,
            "error": None,
            "warnings": warnings,
        }
    expected_index = pd.DatetimeIndex(sorted(all_expected))
    actual_index = pd.DatetimeIndex(sorted(all_actual))
    return {
        "status": "UNAVAILABLE" if calendar_dates is None else "AVAILABLE",
        "expected_trading_dates": int(len(expected_index)),
        "actual_trading_dates": int(len(actual_index)),
        "missing_trading_dates": [value.date().isoformat() for value in expected_index.difference(actual_index)],
        "extra_dates": [value.date().isoformat() for value in actual_index.difference(calendar)],
        "coverage_ratio": (
            float(len(actual_index.intersection(expected_index)) / len(expected_index)) if len(expected_index) else None
        ),
    }, symbols
