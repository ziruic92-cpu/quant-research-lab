from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from quant_lab.data.symbols import SymbolMapper


TUSHARE_PROCESSED_COLUMNS = [
    "date", "symbol", "raw_open", "raw_high", "raw_low", "raw_close",
    "adj_factor", "normalized_adj_factor", "adj_open", "adj_high", "adj_low", "adj_close",
    "volume", "amount", "asset_type", "market", "currency", "raw_price_provider",
    "adjustment_provider", "calendar_provider", "adjustment_method", "adjustment_anchor_date",
    "raw_daily_snapshot_id", "raw_adj_snapshot_id", "schema_version",
]


@dataclass(frozen=True)
class TushareNormalizationResult:
    panel: pd.DataFrame
    anchor_date: str
    anchor_factor: float
    alignment_audit: dict = field(default_factory=dict)


class TushareETFNormalizer:
    """Normalize official Tushare factors using a fixed dataset-end anchor."""

    version = "1.0"
    formula_version = "qfq_fixed_anchor_v1"

    def normalize_symbol(self, daily: object, adj: object, schema_version: str) -> TushareNormalizationResult:
        d = daily.frame.copy(deep=True)
        a = adj.frame.copy(deep=True)
        if d["trade_date"].astype(str).duplicated().any() or a["trade_date"].astype(str).duplicated().any():
            raise ValueError("duplicate symbol-trade_date in Tushare source")
        d["date"] = pd.to_datetime(d["trade_date"], format="%Y%m%d", errors="raise")
        a["date"] = pd.to_datetime(a["trade_date"], format="%Y%m%d", errors="raise")
        merged = d.merge(a[["date", "adj_factor"]], on="date", how="outer", indicator=True, validate="one_to_one")
        unmatched = merged[merged["_merge"] != "both"]
        if not unmatched.empty:
            raise ValueError(f"fund_daily/fund_adj date mismatch: {unmatched[['date','_merge']].head().to_dict('records')}")
        merged = merged.drop(columns="_merge").sort_values("date").reset_index(drop=True)
        for col in ["open", "high", "low", "close", "vol", "amount", "adj_factor"]:
            merged[col] = pd.to_numeric(merged[col], errors="raise")
        anchor = merged.iloc[-1]
        if anchor["adj_factor"] <= 0:
            raise ValueError("anchor adjustment factor must be positive")
        merged["normalized_adj_factor"] = merged["adj_factor"] / float(anchor["adj_factor"])
        for part in ["open", "high", "low", "close"]:
            merged[f"raw_{part}"] = merged[part]
            merged[f"adj_{part}"] = merged[part] * merged["normalized_adj_factor"]
        merged["symbol"] = SymbolMapper.from_tushare(str(daily.symbol))
        merged["volume"] = merged["vol"] * 100.0  # Tushare hand -> minimum share unit.
        merged["amount"] = merged["amount"] * 1000.0  # Tushare thousand CNY -> CNY.
        merged["asset_type"], merged["market"], merged["currency"] = "ETF", "CN", "CNY"
        merged["raw_price_provider"] = merged["adjustment_provider"] = "Tushare"
        merged["calendar_provider"] = "Tushare/trade_cal"
        merged["adjustment_method"] = self.formula_version
        merged["adjustment_anchor_date"] = anchor["date"].date().isoformat()
        merged["raw_daily_snapshot_id"] = daily.snapshot_id
        merged["raw_adj_snapshot_id"] = adj.snapshot_id
        merged["schema_version"] = schema_version
        return TushareNormalizationResult(merged[TUSHARE_PROCESSED_COLUMNS],
                                          anchor["date"].date().isoformat(), float(anchor["adj_factor"]))

    def normalize_symbol_research(
        self,
        daily: object,
        adj: object,
        schema_version: str,
        *,
        verified_orphan_dates: set[str],
        allow_controlled_factor_fill: bool,
    ) -> TushareNormalizationResult:
        """Use real price bars as the date spine and audit every factor mismatch."""

        d = daily.frame.copy(deep=True)
        a = adj.frame.copy(deep=True)
        symbol = str(daily.symbol)
        if d["trade_date"].astype(str).duplicated().any() or a["trade_date"].astype(str).duplicated().any():
            raise ValueError(f"duplicate source date for symbol={symbol}")
        d["date"] = pd.to_datetime(d["trade_date"], format="%Y%m%d", errors="raise")
        a["date"] = pd.to_datetime(a["trade_date"], format="%Y%m%d", errors="raise")
        outer = d[["date"]].merge(a[["date"]], on="date", how="outer", indicator=True, validate="one_to_one")
        left_dates = sorted(outer.loc[outer["_merge"] == "left_only", "date"])
        right_dates = sorted(outer.loc[outer["_merge"] == "right_only", "date"])
        factor_series = a.set_index("date")["adj_factor"].astype(float).sort_index()
        price_dates = sorted(d["date"])
        controlled_fills, orphan_records = [], []

        for date in left_dates:
            previous = factor_series.loc[factor_series.index < date]
            following = factor_series.loc[factor_series.index > date]
            previous_factor = float(previous.iloc[-1]) if len(previous) else None
            next_factor = float(following.iloc[0]) if len(following) else None
            if not allow_controlled_factor_fill or previous_factor is None or next_factor is None or previous_factor != next_factor:
                raise ResearchDateAlignmentError(
                    symbol, daily, adj, left_dates, right_dates,
                    f"fund_daily date lacks provably stable adj_factor: {date.date().isoformat()}",
                )
            factor_series.loc[date] = previous_factor
            controlled_fills.append({
                "symbol": symbol, "date": date.date().isoformat(), "previous_factor": previous_factor,
                "next_factor": next_factor, "fill_method": "bounded_equal_factor",
                "reason": "adj_factor absent while nearest previous and next source factors are equal",
            })

        for date in right_dates:
            date_text = date.date().isoformat()
            key = f"{symbol}:{date_text}"
            if key not in verified_orphan_dates:
                raise ResearchDateAlignmentError(
                    symbol, daily, adj, left_dates, right_dates,
                    f"unverified orphan adjustment record: {date_text}",
                )
            previous_prices = [value for value in price_dates if value < date]
            next_prices = [value for value in price_dates if value > date]
            if not previous_prices or not next_prices:
                raise ResearchDateAlignmentError(symbol, daily, adj, left_dates, right_dates,
                                                 f"orphan adjustment lacks surrounding price bars: {date_text}")
            previous_date, next_date = previous_prices[-1], next_prices[0]
            orphan_factor = float(factor_series.loc[date])
            previous_factor = float(factor_series.loc[previous_date])
            next_factor = float(factor_series.loc[next_date])
            if orphan_factor not in {previous_factor, next_factor}:
                raise ResearchDateAlignmentError(
                    symbol, daily, adj, left_dates, right_dates,
                    f"orphan factor creates an unrecognized transition: {date_text}",
                )
            orphan_records.append({
                "symbol": symbol, "date": date_text, "classification": "verified_orphan_adjustment_record",
                "previous_price_date": previous_date.date().isoformat(), "next_price_date": next_date.date().isoformat(),
                "previous_factor": previous_factor, "orphan_factor": orphan_factor, "next_factor": next_factor,
                "factor_transition_visible_on_next_price_bar": previous_factor != next_factor,
                "price_row_created": False,
            })

        factor_frame = factor_series.rename("adj_factor").reset_index()
        merged = d.merge(factor_frame, on="date", how="left", validate="one_to_one")
        if merged["adj_factor"].isna().any():
            raise ResearchDateAlignmentError(symbol, daily, adj, left_dates, right_dates,
                                             "factor remains missing after controlled alignment")
        for column in ["open", "high", "low", "close", "vol", "amount", "adj_factor"]:
            merged[column] = pd.to_numeric(merged[column], errors="raise")
        merged = merged.sort_values("date").reset_index(drop=True)
        anchor = merged.iloc[-1]
        merged["normalized_adj_factor"] = merged["adj_factor"] / float(anchor["adj_factor"])
        for part in ["open", "high", "low", "close"]:
            merged[f"raw_{part}"] = merged[part]
            merged[f"adj_{part}"] = merged[part] * merged["normalized_adj_factor"]
        merged["symbol"] = SymbolMapper.from_tushare(symbol)
        merged["volume"], merged["amount"] = merged["vol"] * 100.0, merged["amount"] * 1000.0
        merged["asset_type"], merged["market"], merged["currency"] = "ETF", "CN", "CNY"
        merged["raw_price_provider"] = merged["adjustment_provider"] = "Tushare"
        merged["calendar_provider"] = "Tushare/trade_cal"
        merged["adjustment_method"] = self.formula_version
        merged["adjustment_anchor_date"] = anchor["date"].date().isoformat()
        merged["raw_daily_snapshot_id"], merged["raw_adj_snapshot_id"] = daily.snapshot_id, adj.snapshot_id
        merged["schema_version"] = schema_version
        audit = {
            "symbol": symbol, "fund_daily_rows": len(d), "fund_adj_rows": len(a),
            "left_only_dates": [value.date().isoformat() for value in left_dates],
            "right_only_dates": [value.date().isoformat() for value in right_dates],
            "controlled_factor_fills": controlled_fills, "verified_orphan_adjustments": orphan_records,
            "daily_snapshot_path": str(getattr(daily, "directory", "")),
            "adj_snapshot_path": str(getattr(adj, "directory", "")),
        }
        return TushareNormalizationResult(
            merged[TUSHARE_PROCESSED_COLUMNS], anchor["date"].date().isoformat(),
            float(anchor["adj_factor"]), audit,
        )


class ResearchDateAlignmentError(ValueError):
    def __init__(self, symbol: str, daily: object, adj: object, left_dates, right_dates, reason: str) -> None:
        details = {
            "symbol": symbol,
            "requested_start_date": getattr(daily, "metadata", {}).get("start_date"),
            "requested_end_date": getattr(daily, "metadata", {}).get("end_date"),
            "fund_daily_rows": len(daily.frame), "fund_adj_rows": len(adj.frame),
            "fund_daily_min_date": str(daily.frame["trade_date"].astype(str).min()),
            "fund_daily_max_date": str(daily.frame["trade_date"].astype(str).max()),
            "fund_adj_min_date": str(adj.frame["trade_date"].astype(str).min()),
            "fund_adj_max_date": str(adj.frame["trade_date"].astype(str).max()),
            "left_only_dates": [value.date().isoformat() for value in left_dates],
            "right_only_dates": [value.date().isoformat() for value in right_dates],
            "daily_snapshot_path": str(getattr(daily, "directory", "")),
            "adj_snapshot_path": str(getattr(adj, "directory", "")),
            "daily_request_segments": getattr(daily, "metadata", {}).get("request_segments", []),
            "adj_request_segments": getattr(adj, "metadata", {}).get("request_segments", []),
            "reason": reason,
        }
        self.details = details
        super().__init__(f"research date alignment failed: {details}")
