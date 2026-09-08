# 简单 ETF 策略初步统一筛选

- Dataset: `38cc7be1392c33c1`
- Engine: `1.1.1-audited`
- Benchmark ID: `benchmark-a0c0e025f4b4821f`
- Signal/Execution: `t close -> t+1 raw_open`
- Holdout: `LOCKED / NOT RUN`
- Active strategies: `7`

## 结论

这是 Development/Validation 分段重置账户的初步筛选，不是最终策略验证。

- 没有策略同时满足“Validation 绝对收益为正、Sharpe 为正并跑赢两个基准”。
- `low_volatility_rotation` 和 `inverse_volatility_allocation` 在 Validation 明显降低亏损和回撤，
  但绝对收益及 Sharpe 仍为负，只能进入后续内部稳健性检查。
- `short_term_reversal` 在 Development 表现较强，但 Validation 收益 `-13.53%`，且交易成本拖累高，
  不支持直接采用。
- 参数邻域、调仓日扰动和成本压力都不能替代独立样本，不据此回头调参。

## 修正版分段结果

| Split | Strategy | Return | Sharpe | Max drawdown | Excess vs 510300 | Excess vs dynamic equal weight |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| development | cross_sectional_momentum | 21.41% | 0.339 | -23.08% | -0.70% | -46.45% |
| development | momentum_trend | 36.43% | 0.486 | -22.86% | 14.33% | -31.42% |
| development | short_term_reversal | 69.42% | 0.857 | -15.57% | 47.31% | 1.57% |
| development | trend_strength_rotation | 46.65% | 0.575 | -22.45% | 24.55% | -21.20% |
| development | low_volatility_rotation | 75.58% | 1.723 | -8.06% | 53.47% | 7.73% |
| development | volatility_adjusted_momentum | 13.10% | 0.267 | -19.84% | -9.01% | -54.75% |
| development | inverse_volatility_allocation | 44.87% | 1.328 | -8.60% | 22.77% | -22.98% |
| validation | cross_sectional_momentum | -19.68% | -0.871 | -23.95% | 2.81% | -10.78% |
| validation | momentum_trend | -14.85% | -0.716 | -21.96% | 7.63% | -5.96% |
| validation | short_term_reversal | -13.53% | -0.347 | -22.88% | 8.95% | -4.64% |
| validation | trend_strength_rotation | -19.10% | -1.043 | -24.46% | 3.38% | -10.20% |
| validation | low_volatility_rotation | -1.02% | -0.054 | -7.22% | 21.46% | 7.87% |
| validation | volatility_adjusted_momentum | -17.07% | -0.835 | -21.00% | 5.41% | -8.18% |
| validation | inverse_volatility_allocation | -1.72% | -0.126 | -8.79% | 20.76% | 7.17% |

机器结果：
`outputs/research/simple_strategy_benchmark_v1/benchmark-a0c0e025f4b4821f/`

完整内部时间稳健性见
[INTERNAL_TIME_ROBUSTNESS_RESULTS.md](INTERNAL_TIME_ROBUSTNESS_RESULTS.md)。

## 公司行为修正

原初筛使用的 `1.1.0-audited` 在公告 `effective_date` 直接调整份额，但部分 ETF 的 raw price
与复权因子到后续 `factor_observation_date` 才反映拆分/合并，产生虚假 NAV 跳变。
`1.1.1-audited` 改为在已核验的价格反映日开盘前应用份额事件；旧输出仅作历史记录，不再作为当前结论。

## 解释边界

当前结论仍为 `NO SIMPLE STRATEGY VALIDATED`。内部检查可以确定候选优先级，但在 Holdout
一次性运行前，不能把任何策略表述为最终有效。
