# 2018-2023 内部时间稳健性补全

- Dataset: `38cc7be1392c33c1`
- Engine: `1.1.1-audited`
- Validation ID: `internal-validation-cba7c64f5d879ab6`
- Continuous period: `2018-01-02` to `2023-12-29`，1457 个交易日
- Holdout: `LOCKED / NOT RUN`
- Conclusion scope: `INTERNAL TIME ROBUSTNESS / NOT FINAL HOLDOUT VALIDATION`

## 本轮补齐内容

1. 2018-2023 单一初始资金、不中途重置的连续账户路径。
2. 12/24/36 月月末滚动窗口，包含绝对收益、双基准超额、Calmar、成本拖累和跑赢比例。
3. 每个月第一个交易日重新以现金建账，分别持有 1/2/3 年，共 1008 条策略路径。
4. `2018-2019 -> 2020` 至 `2018-2022 -> 2023` 四个扩展起点检查；规则固定，不重新拟合参数。
5. 牛/熊/震荡状态的策略、基准和超额收益，以及上涨/下跌捕获率。
6. 显式零收益现金基准。
7. 10 只 ETF 逐只删除的 leave-one-out universe 敏感性。
8. 同一信号下的 `t+1 raw_open` 与 `t+1 daily VWAP` 反事实执行对照。

## 连续路径

| Strategy | Return | CAGR | Sharpe | Max drawdown | Excess vs 510300 | Excess vs dynamic equal weight | Cost drag |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cross_sectional_momentum | -14.38% | -2.65% | -0.039 | -43.74% | -4.66% | -51.86% | 8.43% |
| momentum_trend | 9.28% | 1.55% | 0.176 | -34.43% | 19.00% | -28.20% | 6.74% |
| short_term_reversal | 36.37% | 5.51% | 0.390 | -28.50% | 46.09% | -1.11% | 50.22% |
| trend_strength_rotation | 15.13% | 2.47% | 0.225 | -30.95% | 24.85% | -22.35% | 8.47% |
| low_volatility_rotation | 69.49% | 9.56% | 1.171 | -9.28% | 79.21% | 32.01% | 3.21% |
| volatility_adjusted_momentum | -16.08% | -2.99% | -0.105 | -40.37% | -6.36% | -53.57% | 10.99% |
| inverse_volatility_allocation | 33.64% | 5.14% | 0.742 | -13.53% | 43.36% | -3.84% | 1.60% |

连续路径只说明同一历史起点下的账户结果。它不能替代多起点分布，也不能作为最终策略选择依据。

## 多起点与滚动证据

`low_volatility_rotation` 是当前内部证据最稳定的候选：

| Test | N | Positive | Beat 510300 | Beat dynamic equal weight |
| --- | ---: | ---: | ---: | ---: |
| Rolling 12m | 60 | 85.0% | 85.0% | 66.7% |
| Rolling 24m | 47 | 91.5% | 95.7% | 66.0% |
| Rolling 36m | 35 | 100.0% | 100.0% | 80.0% |
| Monthly start 1y | 60 | 81.7% | 73.3% | 60.0% |
| Monthly start 2y | 48 | 93.8% | 95.8% | 70.8% |
| Monthly start 3y | 36 | 100.0% | 100.0% | 83.3% |
| Expanding validation years | 4 | 75.0% | 75.0% | 50.0% |

这比单一起点累计收益更有信息，但仍有三项限制：滚动窗口相互重叠、ETF 池只有 10 只、
这些年份已经被用于查看结果，因此不能当作新的独立样本。

## 市场状态与捕获率

低波动轮动在 point-in-time 状态分类中的结果：

- Bear：策略 `-2.48%`，510300 `-31.57%`，超额 `+29.09%`。
- Bull：策略 `+29.22%`，510300 `+44.87%`，超额 `-15.65%`。
- Sideways：策略 `+39.73%`，510300 `+12.07%`，超额 `+27.66%`。
- Up capture：`31.15%`；Down capture：`22.50%`。

这说明其主要特征是降低下行参与度，而不是牛市中追求最高收益。

## Universe 与执行敏感性

- leave-one-out 后，低波动轮动连续收益范围约为 `27.80%` 至 `69.49%`。删除 `518880`
  时结果明显下降，说明仍存在资产依赖，不能把 10 只 ETF 池视为充分分散。
- 次日 VWAP 对照中，低波动轮动收益由 `69.49%` 降至 `66.10%`；方向未反转。
- 正式面板 14218 行中有 1 行 `amount / volume` 超出 OHLC 容差，该行 VWAP 被标记不可用，
  没有删除、截断或用 open 静默替代。
- VWAP 是全日均价反事实，不代表真实订单可以无冲击地按该价格成交。

## 公司行为审计发现

内部连续路径首次暴露 `1.1.0-audited` 的份额事件时点错误：若公告生效日早于 raw price
首次反映日，账户会暂时出现“新份额乘以旧价格”。修复前部分策略曾出现 `+131%/-57%`
的机械跳变；修复后 7 个策略最大绝对单日收益为 `2.8%-8.8%`，且连续主路径全部通过
独立 Decimal 账本复算。

## 当前判断

- `low_volatility_rotation`：可作为唯一优先候选继续研究，但尚未最终验证。
- `short_term_reversal`：部分时间分布较好，但连续成本拖累约 50.22%，当前不可取。
- `inverse_volatility_allocation`：风险较低，但长期未稳定跑赢动态等权基准。
- 其余动量/趋势版本：内部稳定性不足。

因此当前结论是：

```text
INTERNAL ROBUSTNESS MATRIX COMPLETED
LOW VOLATILITY ROTATION = CANDIDATE ONLY
HOLDOUT = LOCKED
```

机器结果：
`outputs/research/simple_strategy_internal_validation_v1/internal-validation-cba7c64f5d879ab6/`
