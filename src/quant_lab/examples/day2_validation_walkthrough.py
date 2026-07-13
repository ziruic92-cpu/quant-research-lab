from __future__ import annotations

import sys
import tempfile
import warnings
from pathlib import Path

import pandas as pd

from quant_lab.data.loaders import load_price_panel_csv, save_price_panel_csv
from quant_lab.data.schema import OPTIONAL_PRICE_COLUMNS, REQUIRED_PRICE_COLUMNS
from quant_lab.data.synthetic import make_price_panel
from quant_lab.data.validation import validate_price_panel


def _title(step: int, title: str) -> None:
    print("\n" + "=" * 88)
    print(f"Step {step}: {title}")
    print("=" * 88)


def _show_table(df: pd.DataFrame, columns: list[str], rows: int = 8) -> None:
    existing = [col for col in columns if col in df.columns]
    print(df[existing].head(rows).to_string(index=False))


def _show_key_values(values: dict[str, object]) -> None:
    for key, value in values.items():
        print(f"{key}: {value}")


def _expect_error(case_name: str, panel: pd.DataFrame, price_col: str = "adj_close") -> None:
    print(f"\n案例：{case_name}")
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Could not infer format")
            validate_price_panel(panel, price_col=price_col)
    except (TypeError, ValueError) as exc:
        print(f"拦截结果：{type(exc).__name__}")
        print(f"错误信息：{exc}")
    else:
        print("拦截结果：未报错，这说明这个案例没有触发 validation。")


def _base_panel() -> pd.DataFrame:
    return make_price_panel(symbols=["AAA", "BBB"], periods=8, seed=7)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("Day 2 Walkthrough: 数据 schema 与 validation")
    print("目标：直观看懂为什么量化项目要先拦截坏行情数据，再做因子、回测和建模。")

    _title(1, "标准行情 schema：哪些列必须存在")
    _show_key_values(
        {
            "required_columns": REQUIRED_PRICE_COLUMNS,
            "optional_columns": OPTIONAL_PRICE_COLUMNS,
            "唯一键": "date + symbol",
            "默认价格列": "adj_close",
        }
    )
    print("\n解释：schema 是项目内部约定。后续因子、标签、回测都假设输入数据满足这个格式。")

    _title(2, "合法 synthetic panel：validation 应该通过")
    panel = _base_panel()
    _show_key_values(
        {
            "rows": len(panel),
            "symbols": panel["symbol"].nunique(),
            "dates": panel["date"].nunique(),
            "date_range": f"{panel['date'].min().date()} -> {panel['date'].max().date()}",
        }
    )
    _show_table(panel, ["date", "symbol", "open", "high", "low", "close", "adj_close", "volume", "amount"])
    validated = validate_price_panel(panel)
    print(f"\nvalidation 结果：通过，返回行数 = {len(validated)}")
    print("解释：好的 validation 不应该改变数据，只应该在数据有明显问题时拦截。")

    _title(3, "坏数据案例 1：缺少必要列")
    missing_col = panel.drop(columns=["adj_close"])
    _show_table(missing_col, ["date", "symbol", "open", "close", "volume", "amount"])
    _expect_error("删除 adj_close", missing_col)
    print("\n解释：后续收益和因子默认用 adj_close。如果缺列还继续跑，错误会在更后面、更难定位的地方爆炸。")

    _title(4, "坏数据案例 2：date + symbol 重复")
    duplicate_key = pd.concat([panel, panel.iloc[[0]]], ignore_index=True)
    _show_table(duplicate_key.sort_values(["symbol", "date"]), ["date", "symbol", "adj_close"])
    _expect_error("同一只资产同一天出现两行", duplicate_key)
    print("\n解释：重复键会让 pct_change、rolling、排序、持仓生成都变得不确定。")
    print("      一行到底代表哪一次行情？如果不知道，后面的研究结论就不可信。")

    _title(5, "坏数据案例 3：日期不可解析")
    bad_date = panel.copy()
    bad_date["date"] = bad_date["date"].astype(object)
    bad_date.loc[0, "date"] = "not-a-date"
    _show_table(bad_date, ["date", "symbol", "adj_close"])
    _expect_error("date 里混入不可转换字符串", bad_date)
    print("\n解释：时间序列研究必须先保证时间轴正确。坏日期会污染排序、窗口计算和训练/测试切分。")

    _title(6, "坏数据案例 4：symbol 为空")
    bad_symbol = panel.copy()
    bad_symbol.loc[0, "symbol"] = "   "
    _show_table(bad_symbol, ["date", "symbol", "adj_close"])
    _expect_error("symbol 是空字符串", bad_symbol)
    print("\n解释：symbol 是资产身份。资产身份缺失时，按 symbol 分组计算收益和因子就没有意义。")

    _title(7, "坏数据案例 5：价格列非数值或为负")
    non_numeric = panel.copy()
    non_numeric["adj_close"] = non_numeric["adj_close"].astype(object)
    non_numeric.loc[0, "adj_close"] = "bad-price"
    _show_table(non_numeric, ["date", "symbol", "adj_close"])
    _expect_error("adj_close 混入非数值", non_numeric)

    negative_price = panel.copy()
    negative_price.loc[1, "adj_close"] = -1
    _show_table(negative_price, ["date", "symbol", "adj_close"])
    _expect_error("adj_close 为负", negative_price)
    print("\n解释：价格列一旦错误，收益、动量、波动率、回测净值都会跟着错。")

    _title(8, "坏数据案例 6：OHLC 逻辑不一致")
    bad_high = panel.copy()
    bad_high.loc[0, "high"] = min(bad_high.loc[0, "open"], bad_high.loc[0, "close"]) - 0.01
    _show_table(bad_high, ["date", "symbol", "open", "high", "low", "close"])
    _expect_error("high 小于 open/close", bad_high)

    bad_low = panel.copy()
    bad_low.loc[0, "low"] = max(bad_low.loc[0, "open"], bad_low.loc[0, "close"]) + 0.01
    _show_table(bad_low, ["date", "symbol", "open", "high", "low", "close"])
    _expect_error("low 大于 open/close", bad_low)
    print("\n解释：OHLC 是行情内部一致性检查。连 high/low 都不合理，说明数据源或清洗过程有问题。")

    _title(9, "坏数据案例 7：成交量或成交额为负")
    bad_volume = panel.copy()
    bad_volume.loc[0, "volume"] = -100
    _show_table(bad_volume, ["date", "symbol", "volume", "amount"])
    _expect_error("volume 为负", bad_volume)

    bad_amount = panel.copy()
    bad_amount.loc[0, "amount"] = -1000
    _show_table(bad_amount, ["date", "symbol", "volume", "amount"])
    _expect_error("amount 为负", bad_amount)
    print("\n解释：成交量和成交额不只是展示字段，后续会用于流动性过滤、交易成本和可交易性判断。")

    _title(10, "CSV loader：读取之后必须立刻 validation")
    with tempfile.TemporaryDirectory() as tmp:
        good_path = Path(tmp) / "good_price_panel.csv"
        bad_path = Path(tmp) / "bad_price_panel.csv"

        save_price_panel_csv(panel, good_path)
        loaded = load_price_panel_csv(good_path)
        print(f"合法 CSV 读取结果：通过，rows = {len(loaded)}")

        broken_csv = panel.drop(columns=["adj_close"])
        broken_csv.to_csv(bad_path, index=False)
        print("\n现在读取一个缺少 adj_close 的 CSV：")
        try:
            load_price_panel_csv(bad_path)
        except ValueError as exc:
            print(f"loader 拦截结果：{exc}")

    print("\n解释：loader 不应该只是 pd.read_csv。数据一进入研究系统，就要排序、标准化列名并校验。")

    _title(11, "今天你要记住的 3 句话")
    print("1. 数据校验是量化研究的入口风控，不是工程洁癖。")
    print("2. date + symbol 是行情面板唯一键，重复会污染收益、因子和回测。")
    print("3. adj_close、OHLC、volume、amount 的合法性决定后续研究是否可信。")


if __name__ == "__main__":
    main()
