from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant_lab.analysis.ic import daily_information_coefficient, information_coefficient_summary
from quant_lab.analysis.quantile import quantile_return_analysis, top_bottom_spread
from quant_lab.analysis.turnover import factor_coverage


def make_factor_report(
    panel: pd.DataFrame,
    factor_col: str | None = None,
    forward_return_col: str = "fwd_ret_5d",
    n_quantiles: int = 5,
    factor_cols: list[str] | tuple[str, ...] | None = None,
) -> dict[str, pd.DataFrame | dict[str, float]]:
    """Build factor diagnostics tables for local research reports."""

    if factor_cols is not None:
        return {
            "ic_summary": {
                col: make_factor_report(
                    panel,
                    factor_col=col,
                    forward_return_col=forward_return_col,
                    n_quantiles=n_quantiles,
                )["ic_summary"]
                for col in factor_cols
            },
            "factors": {
                col: make_factor_report(
                    panel,
                    factor_col=col,
                    forward_return_col=forward_return_col,
                    n_quantiles=n_quantiles,
                )
                for col in factor_cols
            },
        }
    if factor_col is None:
        raise ValueError("factor_col is required when factor_cols is not provided")

    ic = daily_information_coefficient(panel, factor_col, forward_return_col, method="spearman")
    quantile_returns = quantile_return_analysis(
        panel,
        factor_col,
        forward_return_col,
        n_quantiles=n_quantiles,
        min_periods=n_quantiles,
    )
    return {
        "ic": ic,
        "ic_summary": information_coefficient_summary(ic),
        "quantile_returns": quantile_returns,
        "spread": top_bottom_spread(quantile_returns),
        "coverage": factor_coverage(panel, factor_col),
    }


def save_report_tables(report: dict[str, pd.DataFrame | dict[str, float]], output_dir: str | Path) -> None:
    """Save report dictionary tables to CSV files."""

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for key, value in report.items():
        if isinstance(value, pd.DataFrame):
            value.to_csv(out / f"{key}.csv", index=False)
        elif isinstance(value, dict):
            if value and all(isinstance(item, dict) for item in value.values()):
                nested_dir = out / key
                nested_dir.mkdir(parents=True, exist_ok=True)
                for nested_key, nested_value in value.items():
                    if all(isinstance(v, (int, float)) for v in nested_value.values()):
                        pd.DataFrame([nested_value]).to_csv(nested_dir / f"{nested_key}.csv", index=False)
                    else:
                        save_report_tables(nested_value, nested_dir / str(nested_key))
            else:
                pd.DataFrame([value]).to_csv(out / f"{key}.csv", index=False)
