from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant_lab.audit.metrics import max_drawdown_duration


def annual_path_metrics(history: pd.DataFrame, periods_per_year: int = 252) -> pd.DataFrame:
    frame = _history_returns(history)
    rows = []
    for year, group in frame.groupby(frame["date"].dt.year, sort=True):
        rows.append(_path_row(str(year), group, periods_per_year))
    return pd.DataFrame(rows)


def rolling_path_metrics(
    history: pd.DataFrame,
    windows: dict[str, int] | None = None,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    frame = _history_returns(history)
    windows = windows or {"12m": 252, "24m": 504}
    month_end_indices = frame.groupby(frame["date"].dt.to_period("M"), sort=True).tail(1).index
    rows = []
    for label, observations in windows.items():
        if observations <= 1:
            raise ValueError("rolling windows must exceed one observation")
        for end_index in month_end_indices:
            position = frame.index.get_loc(end_index)
            if position + 1 < observations:
                continue
            window = frame.iloc[position + 1 - observations:position + 1]
            rows.append(_path_row(label, window, periods_per_year))
    return pd.DataFrame(rows)


def comparative_path_metrics(
    history: pd.DataFrame,
    primary_history: pd.DataFrame,
    secondary_history: pd.DataFrame | None = None,
    *,
    zero_cost_history: pd.DataFrame | None = None,
    stress_history: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
    periods_per_year: int = 252,
) -> dict:
    aligned = _align_histories(
        history,
        primary_history,
        secondary_history=secondary_history,
        zero_cost_history=zero_cost_history,
        stress_history=stress_history,
    )
    strategy = aligned.rename(columns={"strategy_return": "daily_return"})
    result = _path_row("path", strategy, periods_per_year)
    primary_total = float((1.0 + aligned["primary_return"]).prod() - 1.0)
    active = aligned["strategy_return"] - aligned["primary_return"]
    active_std = float(active.std(ddof=1)) if len(active) > 1 else 0.0
    result.update({
        "primary_benchmark_return": primary_total,
        "excess_vs_primary": result["total_return"] - primary_total,
        "beat_primary": bool(result["total_return"] > primary_total),
        "tracking_error": active_std * math.sqrt(periods_per_year),
        "information_ratio": (
            float(active.mean() / active_std * math.sqrt(periods_per_year))
            if active_std > 0 else float("nan")
        ),
        "cash_benchmark_return": 0.0,
        "excess_vs_cash": result["total_return"],
        "beat_cash": bool(result["total_return"] > 0.0),
    })
    if "secondary_return" in aligned:
        secondary_total = float((1.0 + aligned["secondary_return"]).prod() - 1.0)
        result.update({
            "secondary_benchmark_return": secondary_total,
            "excess_vs_secondary": result["total_return"] - secondary_total,
            "beat_secondary": bool(result["total_return"] > secondary_total),
        })
    if "zero_cost_return" in aligned:
        zero_cost_total = float((1.0 + aligned["zero_cost_return"]).prod() - 1.0)
        result.update({
            "zero_cost_return": zero_cost_total,
            "cost_drag": zero_cost_total - result["total_return"],
        })
    if "stress_return" in aligned:
        stress_total = float((1.0 + aligned["stress_return"]).prod() - 1.0)
        result.update({
            "stress_total_return": stress_total,
            "stress_return_degradation": result["total_return"] - stress_total,
        })
    if trades is not None:
        start, end = pd.Timestamp(aligned["date"].iloc[0]), pd.Timestamp(aligned["date"].iloc[-1])
        trade_frame = trades.copy()
        if len(trade_frame):
            trade_frame["date"] = pd.to_datetime(trade_frame["date"])
            traded_notional = float(
                trade_frame.loc[trade_frame["date"].between(start, end), "notional"].abs().sum()
            )
        else:
            traded_notional = 0.0
        total_asset = pd.to_numeric(
            history.loc[pd.to_datetime(history["date"]).between(start, end), "total_asset"],
            errors="raise",
        )
        result["turnover"] = traded_notional / float(total_asset.mean())
    return result


def rolling_comparative_metrics(
    history: pd.DataFrame,
    primary_history: pd.DataFrame,
    secondary_history: pd.DataFrame | None = None,
    *,
    zero_cost_history: pd.DataFrame | None = None,
    stress_history: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
    windows: dict[str, int] | None = None,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    windows = windows or {"12m": 252, "24m": 504, "36m": 756}
    base = _history_returns(history)
    month_ends = base.groupby(base["date"].dt.to_period("M"), sort=True).tail(1)
    rows: list[dict] = []
    for label, observations in windows.items():
        if int(observations) <= 1:
            raise ValueError("rolling windows must exceed one observation")
        for end_date in month_ends["date"]:
            position = int(base.index[base["date"] == end_date][0])
            if position + 1 < int(observations):
                continue
            start_date = base.iloc[position + 1 - int(observations)]["date"]
            row = comparative_path_metrics(
                _slice_history(history, start_date, end_date),
                _slice_history(primary_history, start_date, end_date),
                _slice_history(secondary_history, start_date, end_date) if secondary_history is not None else None,
                zero_cost_history=(
                    _slice_history(zero_cost_history, start_date, end_date)
                    if zero_cost_history is not None else None
                ),
                stress_history=(
                    _slice_history(stress_history, start_date, end_date)
                    if stress_history is not None else None
                ),
                trades=trades,
                periods_per_year=periods_per_year,
            )
            row["window"] = str(label)
            rows.append(row)
    return pd.DataFrame(rows)


def monthly_start_horizons(
    trading_dates: list[pd.Timestamp], horizons_years: tuple[int, ...] = (1, 2, 3)
) -> pd.DataFrame:
    sessions = pd.DatetimeIndex(sorted(pd.to_datetime(trading_dates).unique()))
    if len(sessions) == 0 or any(int(value) <= 0 for value in horizons_years):
        raise ValueError("valid trading dates and positive horizons are required")
    month_starts = pd.Series(sessions).groupby(sessions.to_period("M"), sort=True).first()
    rows: list[dict] = []
    for start in month_starts:
        start = pd.Timestamp(start)
        for years in horizons_years:
            boundary = start + pd.DateOffset(years=int(years))
            eligible = sessions[(sessions >= start) & (sessions <= boundary)]
            if len(eligible) < 2 or boundary > sessions[-1]:
                continue
            end = pd.Timestamp(eligible[-1])
            rows.append({
                "start_date": start.date().isoformat(),
                "end_date": end.date().isoformat(),
                "horizon_years": int(years),
                "observations": int(len(eligible)),
            })
    return pd.DataFrame(rows)


def expanding_validation_windows(
    initial_year: int, validation_years: tuple[int, ...]
) -> pd.DataFrame:
    rows = []
    for year in validation_years:
        if int(year) <= int(initial_year):
            raise ValueError("validation year must follow initial year")
        rows.append({
            "training_start": f"{int(initial_year):04d}-01-01",
            "training_end": f"{int(year) - 1:04d}-12-31",
            "validation_start": f"{int(year):04d}-01-01",
            "validation_end": f"{int(year):04d}-12-31",
            "validation_year": int(year),
        })
    return pd.DataFrame(rows)


def comparative_regime_metrics(
    history: pd.DataFrame,
    primary_history: pd.DataFrame,
    benchmark_prices: pd.DataFrame,
    *,
    lookback: int = 120,
    bull_threshold: float = 0.10,
    bear_threshold: float = -0.10,
    periods_per_year: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    classified, _ = point_in_time_regime_metrics(
        history,
        benchmark_prices,
        lookback=lookback,
        bull_threshold=bull_threshold,
        bear_threshold=bear_threshold,
        periods_per_year=periods_per_year,
    )
    benchmark = _history_returns(primary_history)[["date", "daily_return"]].rename(
        columns={"daily_return": "benchmark_return"}
    )
    classified = classified.merge(benchmark, on="date", how="left", validate="one_to_one")
    if classified["benchmark_return"].isna().any():
        raise ValueError("regime benchmark return alignment failed")
    rows = []
    for regime, group in classified.groupby("regime", sort=True):
        if regime == "WARMUP":
            continue
        strategy_returns = group["daily_return"].astype(float)
        benchmark_returns = group["benchmark_return"].astype(float)
        strategy_total = float((1.0 + strategy_returns).prod() - 1.0)
        benchmark_total = float((1.0 + benchmark_returns).prod() - 1.0)
        rows.append({
            "regime": regime,
            "observations": int(len(group)),
            "strategy_compounded_return": strategy_total,
            "benchmark_compounded_return": benchmark_total,
            "excess_return": strategy_total - benchmark_total,
            "strategy_daily_win_rate": float((strategy_returns > 0).mean()),
            "benchmark_daily_win_rate": float((benchmark_returns > 0).mean()),
        })
    capture_rows = []
    for label, mask in (
        ("UP", classified["benchmark_return"] > 0),
        ("DOWN", classified["benchmark_return"] < 0),
    ):
        subset = classified.loc[mask]
        strategy_sum = float(subset["daily_return"].sum())
        benchmark_sum = float(subset["benchmark_return"].sum())
        capture_rows.append({
            "market_subset": label,
            "observations": int(len(subset)),
            "strategy_return_sum": strategy_sum,
            "benchmark_return_sum": benchmark_sum,
            "capture_ratio": strategy_sum / benchmark_sum if benchmark_sum != 0 else float("nan"),
        })
    return classified, pd.DataFrame(rows), pd.DataFrame(capture_rows)


def derive_vwap_execution_panel(
    panel: pd.DataFrame, *, price_tolerance: float = 0.002
) -> tuple[pd.DataFrame, dict]:
    required = {"amount", "volume", "raw_open", "raw_low", "raw_high"}
    missing = required.difference(panel.columns)
    if missing:
        raise ValueError(f"VWAP execution panel missing columns: {sorted(missing)}")
    if price_tolerance < 0:
        raise ValueError("price_tolerance must be non-negative")
    out = panel.copy()
    amount = pd.to_numeric(out["amount"], errors="coerce")
    volume = pd.to_numeric(out["volume"], errors="coerce")
    vwap = amount / volume.where(volume > 0)
    low = pd.to_numeric(out["raw_low"], errors="coerce")
    high = pd.to_numeric(out["raw_high"], errors="coerce")
    valid = (
        vwap.notna()
        & np.isfinite(vwap)
        & (vwap > 0)
        & (vwap >= low - float(price_tolerance))
        & (vwap <= high + float(price_tolerance))
    )
    out["original_raw_open"] = out["raw_open"]
    out["derived_daily_vwap"] = vwap.where(valid)
    out["raw_open"] = out["derived_daily_vwap"]
    return out, {
        "rows": int(len(out)),
        "valid_vwap_rows": int(valid.sum()),
        "invalid_vwap_rows": int((~valid).sum()),
        "price_tolerance": float(price_tolerance),
        "formula": "amount_cny / volume_shares",
    }


def point_in_time_regime_metrics(
    history: pd.DataFrame,
    benchmark_prices: pd.DataFrame,
    *,
    lookback: int = 120,
    bull_threshold: float = 0.10,
    bear_threshold: float = -0.10,
    periods_per_year: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if lookback <= 0 or bear_threshold >= bull_threshold:
        raise ValueError("invalid regime definition")
    strategy = _history_returns(history)[["date", "daily_return"]]
    benchmark = benchmark_prices[["date", "adj_close"]].copy()
    benchmark["date"] = pd.to_datetime(benchmark["date"])
    benchmark = benchmark.sort_values("date").drop_duplicates("date")
    benchmark["trailing_return"] = benchmark["adj_close"] / benchmark["adj_close"].shift(lookback) - 1.0
    benchmark["regime"] = np.select(
        [benchmark["trailing_return"] > bull_threshold, benchmark["trailing_return"] < bear_threshold],
        ["BULL", "BEAR"],
        default="SIDEWAYS",
    )
    benchmark.loc[benchmark["trailing_return"].isna(), "regime"] = "WARMUP"
    classified = strategy.merge(
        benchmark[["date", "trailing_return", "regime"]], on="date", how="left", validate="one_to_one"
    )
    if classified["regime"].isna().any():
        raise ValueError("regime benchmark alignment failed")
    rows = []
    for regime, group in classified.groupby("regime", sort=True):
        if regime == "WARMUP":
            continue
        returns = group["daily_return"].astype(float)
        std = float(returns.std(ddof=1)) if len(returns) > 1 else 0.0
        rows.append({
            "regime": regime,
            "observations": int(len(group)),
            "compounded_return_on_regime_days": float((1.0 + returns).prod() - 1.0),
            "annualized_mean_return": float(returns.mean() * periods_per_year),
            "annualized_volatility": std * math.sqrt(periods_per_year),
            "sharpe_ratio": float(returns.mean() / std * math.sqrt(periods_per_year)) if std > 0 else float("nan"),
            "daily_win_rate": float((returns > 0).mean()),
        })
    return classified, pd.DataFrame(rows)


def shift_rebalance_dates(
    rebalance_dates: list[pd.Timestamp], trading_dates: list[pd.Timestamp], offset: int
) -> list[pd.Timestamp]:
    sessions = [pd.Timestamp(value) for value in sorted(pd.to_datetime(trading_dates).unique())]
    positions = {value: index for index, value in enumerate(sessions)}
    shifted = []
    for value in rebalance_dates:
        position = positions[pd.Timestamp(value)] + int(offset)
        if 0 <= position < len(sessions) - 1:
            shifted.append(sessions[position])
    return sorted(set(shifted))


def _history_returns(history: pd.DataFrame) -> pd.DataFrame:
    required = {"date", "daily_return", "nav"}
    missing = required.difference(history.columns)
    if missing:
        raise ValueError(f"history missing columns: {sorted(missing)}")
    out = history[["date", "daily_return", "nav"]].copy()
    out["date"] = pd.to_datetime(out["date"])
    out["daily_return"] = pd.to_numeric(out["daily_return"], errors="raise")
    if out.empty or out["date"].isna().any() or out["date"].duplicated().any():
        raise ValueError("history dates must be non-empty, complete and unique")
    if not np.isfinite(out["daily_return"]).all() or (out["daily_return"] <= -1).any():
        raise ValueError("history daily returns must be finite and greater than -1")
    return out.sort_values("date").reset_index(drop=True)


def _path_row(label: str, frame: pd.DataFrame, periods_per_year: int) -> dict:
    returns = frame["daily_return"].astype(float)
    total_return = float((1.0 + returns).prod() - 1.0)
    observations = max(len(frame), 1)
    annualized_return = float((1.0 + total_return) ** (periods_per_year / observations) - 1.0)
    std = float(returns.std(ddof=1)) if len(returns) > 1 else 0.0
    local_nav = (1.0 + returns).cumprod()
    # Include the wealth of 1 immediately before the first window return.
    drawdown = local_nav / local_nav.cummax().clip(lower=1.0) - 1.0
    maximum_drawdown = float(drawdown.min())
    return {
        "window": label,
        "start_date": frame["date"].iloc[0].date().isoformat(),
        "end_date": frame["date"].iloc[-1].date().isoformat(),
        "observations": int(len(frame)),
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": std * math.sqrt(periods_per_year),
        "sharpe_ratio": float(returns.mean() / std * math.sqrt(periods_per_year)) if std > 0 else float("nan"),
        "maximum_drawdown": maximum_drawdown,
        "drawdown_duration_trading_days": max_drawdown_duration(drawdown),
        "calmar_ratio": annualized_return / abs(maximum_drawdown) if maximum_drawdown < 0 else float("nan"),
        "daily_win_rate": float((returns > 0).mean()),
    }


def _slice_history(history: pd.DataFrame | None, start, end) -> pd.DataFrame:
    if history is None:
        raise ValueError("history is required")
    dates = pd.to_datetime(history["date"])
    return history.loc[dates.between(pd.Timestamp(start), pd.Timestamp(end))].copy()


def _align_histories(
    history: pd.DataFrame,
    primary_history: pd.DataFrame,
    *,
    secondary_history: pd.DataFrame | None,
    zero_cost_history: pd.DataFrame | None,
    stress_history: pd.DataFrame | None,
) -> pd.DataFrame:
    frames = [("strategy_return", history), ("primary_return", primary_history)]
    if secondary_history is not None:
        frames.append(("secondary_return", secondary_history))
    if zero_cost_history is not None:
        frames.append(("zero_cost_return", zero_cost_history))
    if stress_history is not None:
        frames.append(("stress_return", stress_history))
    aligned = None
    for column, frame in frames:
        current = _history_returns(frame)[["date", "daily_return"]].rename(
            columns={"daily_return": column}
        )
        if aligned is not None and not aligned["date"].equals(current["date"]):
            raise ValueError("path history alignment failed: date sets differ")
        aligned = current if aligned is None else aligned.merge(
            current, on="date", how="left", validate="one_to_one"
        )
    if aligned is None or len(aligned) != len(_history_returns(history)):
        raise ValueError("path history alignment failed")
    return aligned.sort_values("date").reset_index(drop=True)
