from __future__ import annotations

from quant_lab.analysis.factor import (
    add_forward_return_label,
    daily_information_coefficient,
    summarize_ic,
)
from quant_lab.backtest.portfolio import (
    infer_forward_return_horizon,
    performance_summary,
    top_quantile_long_only_returns,
)
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.technical import add_momentum_factor, add_simple_returns


def main() -> None:
    panel = make_price_panel(periods=180, seed=42)
    panel = add_simple_returns(panel)
    panel = add_momentum_factor(panel, lookback=20, skip=1)
    panel = add_forward_return_label(panel, horizon=5)

    ic = daily_information_coefficient(panel, "mom_20d", "fwd_ret_5d", method="spearman")
    ic_summary = summarize_ic(ic)
    portfolio = top_quantile_long_only_returns(
        panel,
        factor_col="mom_20d",
        forward_return_col="fwd_ret_5d",
        top_quantile=0.4,
        transaction_cost_bps=10,
    )
    horizon = infer_forward_return_horizon("fwd_ret_5d")
    perf = performance_summary(portfolio, periods_per_year=252 / horizon)

    print("Momentum smoke test")
    print("data_source=synthetic seed=42")
    print(f"rows={len(panel)} symbols={panel['symbol'].nunique()} dates={panel['date'].nunique()}")
    print("factor=mom_20d label=fwd_ret_5d")
    print(
        f"rank_ic_mean={ic_summary['mean']:.6f} "
        f"t_stat={ic_summary['t_stat']:.3f} "
        f"positive_rate={ic_summary['positive_rate']:.2%}"
    )
    print(
        f"total_return={perf['total_return']:.2%} "
        f"annualized_return={perf['annualized_return']:.2%} "
        f"sharpe={perf['sharpe']:.3f} "
        f"max_drawdown={perf['max_drawdown']:.2%} "
        f"mean_turnover={perf['mean_turnover']:.2f} "
        f"holding_period={horizon}d"
    )


if __name__ == "__main__":
    main()
