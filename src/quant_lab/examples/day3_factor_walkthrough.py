from __future__ import annotations

import sys

import pandas as pd

from quant_lab.factors.technical import add_momentum_factor, add_simple_returns


def _title(step: int, title: str) -> None:
    print("\n" + "=" * 88)
    print(f"Step {step}: {title}")
    print("=" * 88)


def _show(panel: pd.DataFrame, columns: list[str], rows: int | None = None) -> None:
    view = panel[columns]
    if rows is not None:
        view = view.head(rows)
    print(view.to_string(index=False))


def _make_hand_calculable_panel() -> pd.DataFrame:
    dates = pd.bdate_range("2026-07-01", periods=6)
    prices = {
        "AAA": [100.0, 102.0, 104.0, 108.0, 107.0, 110.0],
        "BBB": [200.0, 198.0, 196.0, 194.0, 192.0, 190.0],
    }
    rows = [
        {"date": date, "symbol": symbol, "adj_close": prices[symbol][index]}
        for index, date in enumerate(dates)
        for symbol in prices
    ]
    return pd.DataFrame(rows)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("Day 3 Walkthrough: 从历史价格构造收益与动量因子")
    print("目标：看懂 groupby、shift、lookback、skip 和 NaN 分别解决什么问题。")

    panel = _make_hand_calculable_panel()

    _title(1, "准备一份可以手算的小型价格面板")
    _show(panel, ["date", "symbol", "adj_close"])
    print("\n解释：AAA 总体上涨，BBB 持续下跌；每行仍由 date + symbol 唯一确定。")
    print("      使用简单数字，是为了让后面的收益和动量可以直接用计算器复核。")

    _title(2, "错误示范：不按 symbol 分组，收益会跨资产相除")
    wrong = panel.sort_values(["date", "symbol"]).copy()
    wrong["wrong_ret"] = wrong["adj_close"].pct_change()
    correct = panel.sort_values(["date", "symbol"]).copy()
    correct["correct_ret"] = correct.groupby("symbol")["adj_close"].pct_change()
    comparison = wrong[["date", "symbol", "adj_close", "wrong_ret"]].merge(
        correct[["date", "symbol", "correct_ret"]], on=["date", "symbol"]
    )
    _show(comparison, ["date", "symbol", "adj_close", "wrong_ret", "correct_ret"], rows=6)
    print("\n观察第一天 BBB：wrong_ret = 200 / 100 - 1 = 100%，这是把 BBB 和 AAA 相除了。")
    print("正确做法先 groupby('symbol')，每只资产只和自己的上一期价格比较。")

    _title(3, "add_simple_returns：每只资产独立计算一日收益")
    returns = add_simple_returns(panel)
    returns["previous_price"] = returns.groupby("symbol", sort=False)["adj_close"].shift(1)
    _show(returns, ["date", "symbol", "previous_price", "adj_close", "ret_1d"])
    print("\n公式：ret_1d[t] = price[t] / price[t-1] - 1")
    print("AAA 第二天：102 / 100 - 1 = 2%；BBB 第二天：198 / 200 - 1 = -1%。")
    print("每只资产第一行没有自己的上一期价格，所以 ret_1d 是 NaN，这是正确结果。")

    _title(4, "动量拆解：把 shift 后的分子、分母直接打印出来")
    lookback = 3
    skip = 1
    momentum = add_momentum_factor(panel, lookback=lookback, skip=skip, name="mom_3d_skip1")
    grouped = momentum.groupby("symbol", sort=False)["adj_close"]
    momentum["numerator_price_t_minus_1"] = grouped.shift(skip)
    momentum["denominator_price_t_minus_4"] = grouped.shift(lookback + skip)
    _show(
        momentum,
        [
            "date",
            "symbol",
            "adj_close",
            "numerator_price_t_minus_1",
            "denominator_price_t_minus_4",
            "mom_3d_skip1",
        ],
    )
    print("\n公式：mom_3d_skip1[t] = price[t-1] / price[t-4] - 1")
    print("因子日期是 t，但使用的信息最晚只到 t-1。")

    _title(5, "手算一行，并与程序结果核对")
    aaa = momentum[momentum["symbol"] == "AAA"].reset_index(drop=True)
    target_row = 4
    signal_date = aaa.loc[target_row, "date"].date()
    numerator = aaa.loc[target_row - skip, "adj_close"]
    denominator = aaa.loc[target_row - lookback - skip, "adj_close"]
    manual_value = numerator / denominator - 1
    code_value = aaa.loc[target_row, "mom_3d_skip1"]
    print(f"signal_date: {signal_date}")
    print(f"numerator = price[t-1] = {numerator:.2f}")
    print(f"denominator = price[t-4] = {denominator:.2f}")
    print(f"manual_value = {numerator:.2f} / {denominator:.2f} - 1 = {manual_value:.2%}")
    print(f"code_value: {code_value:.2%}")
    print(f"manual_equals_code: {abs(manual_value - code_value) < 1e-12}")

    _title(6, "比较 skip=0 与 skip=1：区别取决于你的交易时点")
    skip0 = add_momentum_factor(panel, lookback=3, skip=0, name="mom_3d_skip0")
    skip1 = add_momentum_factor(skip0, lookback=3, skip=1, name="mom_3d_skip1")
    aaa_compare = skip1[skip1["symbol"] == "AAA"]
    _show(aaa_compare, ["date", "symbol", "adj_close", "mom_3d_skip0", "mom_3d_skip1"])
    print("\nskip=0 使用 price[t]：只有在收盘后生成信号、下一期交易时才合理。")
    print("skip=1 使用 price[t-1]：如果研究假设在 t 日收盘前或开盘时决策，它更保守。")
    print("关键不是机械地说 skip=0 一定错误，而是因子可用时点必须早于实际成交时点。")

    _title(7, "修改当天价格：观察哪个因子会被当天收盘价影响")
    changed = panel.copy()
    target_date = aaa_compare.iloc[4]["date"]
    mask = (changed["symbol"] == "AAA") & (changed["date"] == target_date)
    changed.loc[mask, "adj_close"] = 999.0
    changed = add_momentum_factor(changed, lookback=3, skip=0, name="mom_3d_skip0")
    changed = add_momentum_factor(changed, lookback=3, skip=1, name="mom_3d_skip1")
    before = aaa_compare[aaa_compare["date"] == target_date].iloc[0]
    after = changed[(changed["symbol"] == "AAA") & (changed["date"] == target_date)].iloc[0]
    experiment = pd.DataFrame(
        [
            {
                "case": "原始当天价格",
                "adj_close_t": before["adj_close"],
                "mom_3d_skip0": before["mom_3d_skip0"],
                "mom_3d_skip1": before["mom_3d_skip1"],
            },
            {
                "case": "当天价格改成 999",
                "adj_close_t": after["adj_close"],
                "mom_3d_skip0": after["mom_3d_skip0"],
                "mom_3d_skip1": after["mom_3d_skip1"],
            },
        ]
    )
    _show(experiment, ["case", "adj_close_t", "mom_3d_skip0", "mom_3d_skip1"])
    print("\n结果：skip=0 会随当天价格改变；skip=1 在当天保持不变。")
    print("这就是用实验检查因子信息边界，而不是只凭函数名猜测。")

    _title(8, "为什么前几行是 NaN")
    valid_counts = (
        momentum.groupby("symbol")["mom_3d_skip1"]
        .agg(total_rows="size", valid_rows="count")
        .reset_index()
    )
    valid_counts["missing_rows"] = valid_counts["total_rows"] - valid_counts["valid_rows"]
    _show(valid_counts, ["symbol", "total_rows", "valid_rows", "missing_rows"])
    print("\nlookback=3、skip=1 需要 t-1 和 t-4 两个历史位置。")
    print("因此每只资产前 lookback + skip = 4 行没有足够历史，出现 NaN 是窗口定义的结果。")
    print("不能为了让表格好看就随意 fillna(0)，否则会凭空制造因子值。")

    _title(9, "今天必须记住的 4 句话")
    print("1. groupby(symbol) 保证每只资产只使用自己的历史价格。")
    print("2. shift(k) 表示向过去取第 k 期数据，是控制信息时间边界的核心工具。")
    print("3. lookback 决定观察多长历史，skip 决定最近多少期信息不使用。")
    print("4. 因子是否存在未来函数，必须结合信号生成时点和成交时点判断。")


if __name__ == "__main__":
    main()
