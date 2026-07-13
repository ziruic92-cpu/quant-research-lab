"""Factor diagnostics and research analysis."""

from quant_lab.analysis.factor import add_forward_return_label, add_forward_return_labels, summarize_ic
from quant_lab.analysis.ic import daily_information_coefficient, information_coefficient_summary
from quant_lab.analysis.quantile import quantile_return_analysis, top_bottom_spread
from quant_lab.analysis.report import make_factor_report, save_report_tables
from quant_lab.analysis.turnover import factor_coverage, factor_rank_autocorrelation, quantile_turnover

__all__ = [
    "add_forward_return_label",
    "add_forward_return_labels",
    "daily_information_coefficient",
    "factor_coverage",
    "factor_rank_autocorrelation",
    "information_coefficient_summary",
    "make_factor_report",
    "quantile_return_analysis",
    "quantile_turnover",
    "save_report_tables",
    "summarize_ic",
    "top_bottom_spread",
]
