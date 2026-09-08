# 简单策略统一回测设计

## 目标

在冻结的 10 只 ETF 日频数据上，比较多个不依赖机器学习的简单策略。研究只改变信号和目标权重，复用 Phase 4A 已审计的公司行为、费用、流动性、成交和账户账本。

## 统一口径

- Universe：Phase 3A 预声明的 10 只 ETF。
- Signal：`t` 日收盘后，所有特征只使用 `t` 及以前数据。
- Execution：`t+1 raw_open`，按 100 份整手、lagged ADV 容量和统一成本成交。
- Valuation：`raw_close`；公司行为使用已核验 event book。
- Split：Development 2018-2021、Validation 2022-2023；Holdout 2024+ 锁定。
- Benchmark：510300 cost-aware Buy-and-Hold、动态可用 ETF 等权。
- Robustness：年度、滚动 12/24 月、point-in-time 市场状态、成本压力、调仓日偏移 `-3/-1/0/+1/+3` 和预注册参数邻域。

## 策略

1. `cross_sectional_momentum`：60-5 横截面动量 Top 3。
2. `momentum_trend`：60-5 动量 Top 3，并要求价格高于 SMA120。
3. `short_term_reversal`：过去 5 日收益最低的 3 只 ETF。
4. `trend_strength_rotation`：`price / SMA120 - 1` 最高且为正的 3 只 ETF。
5. `low_volatility_rotation`：60 日年化波动率最低的 3 只 ETF。
6. `volatility_adjusted_momentum`：`momentum / volatility` 最高的 3 只 ETF。
7. `inverse_volatility_allocation`：对可投资 ETF 按 60 日逆波动率配置。

等权 Top 3 固定每个槽位为 1/3；不足 3 只时剩余资金保持现金，避免事后放大通过筛选的资产。

参数敏感性只检查预注册邻域：动量 `40-5/60-5/120-20`、反转 `3/5/10` 日、趋势 `SMA60/120/200`、波动率 `20/60/120` 日。结果用于判断脆弱性，不从 Validation 中挑选赢家。

## 不纳入本轮的策略

价值、质量、成长、事件、配对/市场中性、可转债、期货 CTA、期权和高频策略需要当前面板没有的 point-in-time 基本面、事件、借券、衍生品或日内数据。它们属于后续独立数据项目，不能用 ETF OHLCV 伪造回测。

## 结论门槛

不以单一起点累计收益或 Sharpe 判定策略。必须同时观察 Validation、相对两个基准、回撤、换手、成本拖累、滚动窗口、市场状态和调仓日敏感性。工程运行成功不等于策略有效。
