from __future__ import annotations

from pathlib import Path

from quant_lab.analysis.factor import add_forward_return_label
from quant_lab.backtest.engine import run_factor_backtest
from quant_lab.data.synthetic import make_price_panel
from quant_lab.factors.library import build_factor_panel


def main() -> None:
    panel = make_price_panel(periods=260, seed=11)
    panel = build_factor_panel(panel)
    panel = add_forward_return_label(panel, horizon=5)

    result = run_factor_backtest(
        panel,
        factor_col="mom_20d",
        forward_return_col="fwd_ret_5d",
        mode="long_only",
        quantile=0.3,
        transaction_cost_bps=10,
    )
    output_dir = Path("outputs/backtest_demo")
    output_dir.mkdir(parents=True, exist_ok=True)
    result["returns"].to_csv(output_dir / "portfolio_returns.csv", index=False)
    result["weights"].to_csv(output_dir / "weights.csv", index=False)

    summary = result["summary"]
    print("Backtest demo")
    print("data_source=synthetic seed=11")
    print("factor=mom_20d label=fwd_ret_5d mode=long_only quantile=0.3 cost_bps=10 holding_period=5d")
    print(
        f"total_return={summary['total_return']:.2%} "
        f"annualized_return={summary['annualized_return']:.2%} "
        f"sharpe={summary['sharpe']:.3f} "
        f"max_drawdown={summary['max_drawdown']:.2%}"
    )
    print(f"saved={output_dir}")


if __name__ == "__main__":
    main()
