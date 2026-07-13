from __future__ import annotations

from quant_lab.analysis.factor import add_forward_return_label
from quant_lab.analysis.report import make_factor_report, save_report_tables
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.library import build_factor_panel


def main() -> None:
    panel = make_price_panel(periods=220, seed=7)
    panel = build_factor_panel(panel)
    panel = add_forward_return_label(panel, horizon=5)

    factor_cols = ["mom_20d", "rev_5d", "vol_20d", "ma_ratio_5_20", "rsi_14d"]
    report = make_factor_report(panel, factor_cols=factor_cols, forward_return_col="fwd_ret_5d")
    save_report_tables(report, output_dir="outputs/factor_research_demo")

    print("Factor research demo")
    print("data_source=synthetic seed=7")
    print(f"rows={len(panel)} symbols={panel['symbol'].nunique()} dates={panel['date'].nunique()}")
    for factor, summary in report["ic_summary"].items():
        print(
            f"{factor}: rank_ic_mean={summary['mean']:.6f} "
            f"t_stat={summary['t_stat']:.3f} "
            f"positive_rate={summary['positive_rate']:.2%}"
        )
    print("saved=outputs/factor_research_demo")


if __name__ == "__main__":
    main()
