# 14 天 v1.0 重构计划：quant-research-lab

开始日期：2026-07-05
目标版本：v1.0 本地量化研究框架
工作方式：先保留最小闭环，再分层重构和补测试
范围边界：不做 Web 服务、不监听端口、不做实盘下单、不接券商交易接口。

当前实现状态：v1.0 框架主体已经搭建完成。后续 14 天学习应按本文顺序逐层阅读、运行、微改和复述。每天不要只看文档，必须至少跑一个命令、读一个模块、改一个小点或写一段研究解释。

## 0. 总目标

把当前 `quant-research-lab` 从教学 smoke test 升级为一个本地可运行、可测试、可扩展、可复现的 v1.0 量化研究框架。

当前闭环必须保持可运行：

```text
price panel -> factor -> forward return label -> RankIC -> top quantile long-only portfolio -> backtest result
```

v1.0 目标闭环：

```text
data ingestion / synthetic data
  -> data validation
  -> return calculation
  -> factor library
  -> factor transform / neutralization / ranking
  -> forward return labels
  -> IC / RankIC / quantile return / turnover / coverage
  -> portfolio construction
  -> transaction cost / slippage
  -> backtest engine
  -> performance summary
  -> report output
  -> tests and documentation
```

## 1. 重构原则

1. 每天必须保持项目可运行。
2. 先新增模块和测试，再替换旧实现。
3. 不破坏 `python -m quant_lab.examples.momentum_smoke`。
4. 每个核心函数都要有 type hints 和 docstring。
5. DataFrame 输入不原地修改，统一 copy。
6. 时间序列计算必须按 `symbol` 分组。
7. 横截面计算必须按 `date` 分组。
8. 因子只使用信号日及以前可得信息。
9. forward return 只能作为标签，不能混入信号构造。
10. 优先 `pandas`、`numpy`、`matplotlib`、`unittest`，避免重依赖。
11. examples 不依赖本地绝对路径。
12. 模拟数据只用于工程测试，不解释成投资结论。

## 2. 每日固定节奏

```text
30 分钟：读取 task_plan / findings / progress，确认当天范围
60 分钟：审查当天相关旧代码和测试
180-240 分钟：实现当天模块和测试
30-60 分钟：跑验收命令，记录 progress
30 分钟：更新文档或学习记录
```

每天结束必须记录：

- 修改了哪些文件；
- 新增了哪些函数；
- 跑了哪些测试；
- 哪些风险还没覆盖；
- 原有 smoke 是否仍然通过。

## 3. Day 1：完整仓库审查和 v1.0 架构冻结

目标：不写大量代码，先锁定当前状态和模块边界。

读取：

- `src/quant_lab/data/synthetic.py`
- `src/quant_lab/factors/technical.py`
- `src/quant_lab/analysis/factor.py`
- `src/quant_lab/backtest/portfolio.py`
- `src/quant_lab/examples/momentum_smoke.py`
- `tests/`
- `README.md`
- `PROJECT_OVERVIEW.md`
- `pyproject.toml`

任务：

1. 画出当前最小闭环。
2. 列出现有函数和它们的输入输出。
3. 确定新模块结构：

```text
data: schema, validation, loaders, synthetic
factors: technical, transform, neutralize, library
analysis: factor, ic, quantile, turnover, report
backtest: weights, costs, portfolio, performance, engine
risk: metrics
utils: checks, logging, config
examples: smoke, factor_research_demo, backtest_demo
tests: module-level + integration
```

输出：

- 更新 `task_plan.md`
- 更新 `findings.md`
- 新增或更新 `docs/study_sessions/day1-v1-audit.md`

验收：

```powershell
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m unittest discover tests -v
python -m quant_lab.examples.momentum_smoke
```

## 4. Day 2：数据 schema 和 validation

目标：建立标准行情面板校验层。

新增或修改：

- `src/quant_lab/data/schema.py`
- `src/quant_lab/data/validation.py`
- `tests/test_validation.py`

实现：

- `REQUIRED_PRICE_COLUMNS`
- `OPTIONAL_PRICE_COLUMNS`
- `validate_price_panel(panel, price_col="adj_close")`

检查：

1. 必要列存在；
2. `date` 可转换为 datetime；
3. `symbol` 非空；
4. `price_col` 存在且非负；
5. 每个 symbol 内部 date 不重复；
6. high / low 合法；
7. volume / amount 非负；
8. 错误信息明确。

验收：

- 正常 synthetic panel 通过；
- 删除必要列会报清楚错误；
- 制造重复 date-symbol 会报错；
- high/low 异常会报错。

## 5. Day 3：增强 synthetic 和 CSV loaders

目标：数据入口可测试、可复现、可从本地 CSV 接入。

修改：

- `src/quant_lab/data/synthetic.py`

新增：

- `src/quant_lab/data/loaders.py`
- `tests/test_synthetic.py`
- CSV loader 相关测试

实现：

- 增强 `make_price_panel` 参数：
  - `symbols`
  - `periods`
  - `seed`
  - `start_price`
  - `base_drift`
  - `volatility`
  - `missing_rate`
  - `sector_map`
  - `start_date`
  - `end_date`
- `load_price_panel_csv`
- `save_price_panel_csv`

要求：

- 同 seed 输出一致；
- 默认 5 只股票；
- 可生成 sector；
- 输出按 `date, symbol` 排序；
- 通过 `validate_price_panel`；
- 模拟数据 docstring 明确“不代表真实市场”。

## 6. Day 4：技术因子库扩展

目标：把 `technical.py` 从单一 momentum 扩展为基础技术因子库。

修改：

- `src/quant_lab/factors/technical.py`
- `tests/test_technical_factors.py`

保留并增强：

- `add_simple_returns`
- `add_momentum_factor`

新增：

- `add_log_returns`
- `add_reversal_factor`
- `add_volatility_factor`
- `add_volume_momentum_factor`
- `add_moving_average_ratio`
- `add_rsi_factor`

验收：

- 所有函数按 `symbol` 分组；
- 所有函数不修改输入；
- momentum、reversal、volatility、moving average ratio 至少有手工计算测试；
- 默认列名清楚，如 `mom_20d`、`rev_5d`、`vol_20d`。

## 7. Day 5：因子 transform 和 neutralize

目标：实现横截面因子处理能力。

新增：

- `src/quant_lab/factors/transform.py`
- `src/quant_lab/factors/neutralize.py`
- 对应测试

实现 transform：

- `winsorize_by_date`
- `zscore_by_date`
- `rank_by_date`
- `demean_by_date`
- `fillna_by_date_median`

实现 neutralize：

- `neutralize_by_date`

要求：

- 全部按 `date` 分组；
- 默认生成新列；
- 全 NaN、常数列、样本不足时稳健；
- neutralize 使用 `numpy.linalg.lstsq`，不引入 statsmodels；
- docstring 明确这是教学版中性化，不是完整 Barra 模型。

## 8. Day 6：factor library 和 forward labels

目标：让常见因子和标签可以批量构建。

新增：

- `src/quant_lab/factors/library.py`

增强：

- `src/quant_lab/analysis/factor.py`
- `tests/test_factor_labels.py`

实现：

- `build_factor_panel`
- `add_forward_return_label`
- `add_forward_return_labels`

要求：

- 标签按 `symbol` 分组；
- 公式为 `price[t+h] / price[t] - 1`；
- 最后 h 行自然为 NaN；
- docstring 明确 forward return 是标签，不是可交易信号。

验收：

- forward return 手工测试；
- 不同股票不会串数据；
- 原有 `momentum_smoke` 仍然能跑。

## 9. Day 7：IC、分组收益、覆盖率和换手分析

目标：补齐 mini-Alphalens 核心能力。

新增或拆分：

- `src/quant_lab/analysis/ic.py`
- `src/quant_lab/analysis/quantile.py`
- `src/quant_lab/analysis/turnover.py`

增强或保留兼容：

- `src/quant_lab/analysis/factor.py`

实现：

- `daily_information_coefficient(..., min_periods=3)`，返回 `date, ic, n`
- `information_coefficient_summary`
- `quantile_return_analysis`
- `top_bottom_spread`
- `factor_coverage`
- `factor_rank_autocorrelation`
- `quantile_turnover`

测试：

- 完全同向 Spearman IC = 1；
- 完全反向 Spearman IC = -1；
- 样本不足返回 NaN；
- qcut 失败不崩；
- spread 计算正确。

## 10. Day 8：权重、换手和成本模型

目标：把组合构建从 `portfolio.py` 中拆出来。

新增：

- `src/quant_lab/backtest/weights.py`
- `src/quant_lab/backtest/costs.py`
- `tests/test_weights.py`
- `tests/test_costs.py`

实现：

- `build_top_quantile_weights`
- `build_long_short_quantile_weights`
- `calculate_turnover`
- `apply_transaction_costs`
- `apply_slippage`

要求：

- long-only 每日权重和为 1；
- long-short 权重方向清楚；
- 第一日 turnover 定义明确；
- `net_return = gross_return - transaction_cost`；
- 不做复杂市场冲击模型。

## 11. Day 9：组合收益和回测引擎

目标：形成可复用的回测入口。

增强：

- `src/quant_lab/backtest/portfolio.py`

新增：

- `src/quant_lab/backtest/engine.py`
- `tests/test_backtest_engine.py`

实现：

- `compute_portfolio_returns`
- 增强 `top_quantile_long_only_returns`
- `run_factor_backtest`

要求：

- 明确权重和 forward return 的时间对齐；
- 检查 `date, symbol` 匹配；
- 返回：

```text
date, gross_return, turnover, transaction_cost, net_return, n_holdings
```

`run_factor_backtest` 返回：

```python
{
    "weights": weights,
    "returns": portfolio_returns,
    "summary": performance_dict,
}
```

## 12. Day 10：绩效和风险指标

目标：把回测结果变成可解释的绩效报告。

新增或迁移：

- `src/quant_lab/backtest/performance.py`
- `src/quant_lab/risk/__init__.py`
- `src/quant_lab/risk/metrics.py`
- `tests/test_performance.py`

实现 performance：

- `performance_summary`
- `equity_curve`
- `drawdown_series`
- `max_drawdown`
- `rolling_sharpe`

实现 risk：

- `value_at_risk`
- `conditional_value_at_risk`
- `beta_to_benchmark`
- `correlation_to_benchmark`
- `tracking_error`
- `information_ratio`

要求：

- 空数据不崩；
- std 为 0 时 Sharpe 返回 NaN；
- 日期对齐；
- 指标 docstring 解释含义。

## 13. Day 11：报告输出、配置和日志

目标：支持本地研究报告输出和可复现配置。

新增：

- `src/quant_lab/analysis/report.py`
- `src/quant_lab/utils/__init__.py`
- `src/quant_lab/utils/config.py`
- `src/quant_lab/utils/logging.py`
- `configs/default.json`
- `configs/momentum_demo.json`

实现：

- `make_factor_report`
- `save_report_tables`
- `load_config`
- `get_logger`

要求：

- report 保存 `ic.csv`、`ic_summary.csv`、`quantile_returns.csv`、`spread.csv`、`coverage.csv`；
- 输出目录不存在时自动创建；
- 本项目当前使用 JSON，避免新增 PyYAML 依赖；
- 核心库函数不 print，examples 可以 print 摘要。

## 14. Day 12：examples 和本地演示

目标：让用户可以直接跑 demo。

增强：

- `src/quant_lab/examples/momentum_smoke.py`

新增：

- `src/quant_lab/examples/factor_research_demo.py`
- `src/quant_lab/examples/backtest_demo.py`

要求 `momentum_smoke` 输出：

```text
Momentum smoke test
This is a deterministic synthetic-data smoke test.
It verifies the research pipeline; it is not an investment conclusion.

rows=...
symbols=...
dates=...
factor=mom_20d
label=fwd_ret_5d
rank_ic_mean=...
rank_ic_t_stat=...
rank_ic_positive_rate=...
total_return=...
annualized_return=...
sharpe=...
max_drawdown=...
turnover_mean=...
```

验收命令：

```powershell
python -m quant_lab.examples.momentum_smoke
python -m quant_lab.examples.factor_research_demo
python -m quant_lab.examples.backtest_demo
```

## 15. Day 13：测试矩阵补全和回归检查

目标：补齐附件要求的测试覆盖。

测试文件至少包括：

- `tests/test_synthetic.py`
- `tests/test_validation.py`
- `tests/test_technical_factors.py`
- `tests/test_factor_labels.py`
- `tests/test_ic.py`
- `tests/test_quantile_analysis.py`
- `tests/test_weights.py`
- `tests/test_costs.py`
- `tests/test_performance.py`
- `tests/test_backtest_engine.py`
- `tests/test_integration_smoke.py`

必须覆盖：

- 数据 schema；
- 收益率；
- 因子；
- 标签；
- IC；
- 分组收益；
- 权重；
- 成本；
- 绩效；
- 完整集成闭环。

验收：

```powershell
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m unittest discover tests -v
```

## 16. Day 14：文档、最终验收和交付总结

目标：把 v1.0 框架讲清楚，并保留未来升级边界。

更新：

- `README.md`
- `PROJECT_OVERVIEW.md`
- `docs/TWO_WEEK_DEEP_STUDY_PLAN.md`
- `progress.md`
- `findings.md`

README 必须包含：

- 项目定位；
- 最小闭环；
- 安装依赖；
- 运行测试；
- 运行 examples；
- 核心概念解释；
- 防未来函数原则；
- 局限性。

最终验收命令：

```powershell
cd D:\code\quant-research-lab
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m unittest discover tests -v
python -m quant_lab.examples.momentum_smoke
python -m quant_lab.examples.factor_research_demo
python -m quant_lab.examples.backtest_demo
```

最终总结必须回答：

1. 修改了哪些文件；
2. 新增了哪些文件；
3. 每个模块现在负责什么；
4. 新增了哪些核心函数；
5. 新增了哪些测试；
6. 如何运行测试；
7. 如何运行 examples；
8. 如何用 CSV 接入自己的真实数据；
9. 当前框架已经能做什么；
10. 当前框架还不能做什么；
11. 未来可以继续升级什么。

## 17. 每天如何继续

每天开始时直接说：

```text
开始 v1 Day X
```

我会读取：

- `task_plan.md`
- `findings.md`
- `progress.md`
- `docs/TWO_WEEK_DEEP_STUDY_PLAN.md`
- 当天相关源码和测试

然后按当天计划执行代码重构、测试和文档更新。

## 18. 每天代码入口速查

| 天数 | 先跑的命令 | 重点读的代码 |
|---|---|---|
| Day 1 | `python -m quant_lab.examples.momentum_smoke` | `src/quant_lab/examples/momentum_smoke.py` |
| Day 2 | `python -m unittest tests.test_validation -v` | `src/quant_lab/data/validation.py` |
| Day 3 | `python -m unittest tests.test_validation -v` | `src/quant_lab/data/synthetic.py`, `src/quant_lab/data/loaders.py` |
| Day 4 | `python -m unittest tests.test_technical_factors -v` | `src/quant_lab/factors/technical.py` |
| Day 5 | `python -m unittest discover tests -v` | `src/quant_lab/factors/transform.py`, `src/quant_lab/factors/neutralize.py` |
| Day 6 | `python -m unittest tests.test_factor_pipeline -v` | `src/quant_lab/factors/library.py`, `src/quant_lab/analysis/factor.py` |
| Day 7 | `python -m unittest tests.test_analysis_modules -v` | `src/quant_lab/analysis/ic.py`, `src/quant_lab/analysis/quantile.py`, `src/quant_lab/analysis/turnover.py` |
| Day 8 | `python -m unittest tests.test_backtest_modules -v` | `src/quant_lab/backtest/weights.py`, `src/quant_lab/backtest/costs.py` |
| Day 9 | `python -m quant_lab.examples.backtest_demo` | `src/quant_lab/backtest/portfolio.py`, `src/quant_lab/backtest/engine.py` |
| Day 10 | `python -m unittest tests.test_risk_utils -v` | `src/quant_lab/backtest/performance.py`, `src/quant_lab/risk/metrics.py` |
| Day 11 | `python -m quant_lab.examples.factor_research_demo` | `src/quant_lab/analysis/report.py`, `src/quant_lab/utils/config.py` |
| Day 12 | 三个 examples 全部跑一遍 | `src/quant_lab/examples/` |
| Day 13 | `python -m unittest discover tests -v` | `tests/` |
| Day 14 | 测试 + 三个 examples | `README.md`, `PROJECT_OVERVIEW.md`, `progress.md` |

每天学习顺序固定为：

```text
先跑 examples -> 看调用链 -> 改一个小参数 -> 跑测试 -> 写 5-10 行结论
```
