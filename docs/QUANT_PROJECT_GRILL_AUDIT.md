# quant-research-lab 严苛拷问审查

审查日期：2026-07-07
审查角色：量化研究员 / 量化开发工程师 / 面试官
审查方法：按 `grill-me` 思路，不默认项目完善；逐层追问假设、证据、风险、面试解释和下一步。

## 0. 总结论

这个项目现在**不是“足够完善的量化研究项目”**。更准确的判断是：

| 标准 | 结论 | 解释 |
|---|---|---|
| 作为入门学习骨架 | 合格 | 已经覆盖数据、因子、标签、IC、分组、回测、风险、报告、测试。 |
| 作为简历项目 v0.5 | 勉强可讲 | 能展示研究流程和 Python 工程意识，但必须主动说明局限。 |
| 作为量化研究实习强项目 | 不够 | 缺真实数据、严谨回测口径、样本外、成本模型、风险暴露、报告图表。 |
| 作为真实策略研究平台 | 明显不够 | 当前 synthetic + forward-return 诊断不能替代真实组合回测。 |

一句话判断：

```text
它已经是一个好的“量化研究学习脚手架”，但还不是一个足够有说服力的“量化研究作品”。
```

如果现在拿去面试，正确说法不是“我做了一个完整量化框架”，而是：

```text
我搭了一个本地可复现的研究框架雏形，用来训练因子研究流程；它目前完成了 synthetic 闭环和基础模块，但我清楚它还缺真实数据、非重叠回测、样本外检验和更严谨的风险模型。
```

## 1. 最严重问题

### P0：5 日 forward return 被当成逐日可复利收益，回测口径不严谨

2026-07-07 修正状态：已做第一轮修复。当前 `top_quantile_long_only_returns` 和 `run_factor_backtest` 默认会从 `fwd_ret_5d` 推断 5 日持有期，并使用非重叠调仓日期生成组合收益；`performance_summary` 也会在 engine 中使用 `252 / horizon` 作为年化频率。注意：这仍是研究级 holding-period backtest，不是撮合级交易模拟；overlapping sub-portfolios 尚未实现。

位置：

- `src/quant_lab/analysis/factor.py:24-27`
- `src/quant_lab/backtest/portfolio.py:35-49`
- `src/quant_lab/backtest/portfolio.py:65-70`

现在的标签定义是：

```text
fwd_ret_5d[t] = price[t+5] / price[t] - 1
```

这是一个 5 日未来收益标签。它适合做 IC、分组收益、预测标签，但现在 `compute_portfolio_returns` 直接把这个 5 日收益按每个 signal date 聚合，然后在 `nav` 里逐日复利：

```text
date t     使用 t -> t+5 收益
date t+1   使用 t+1 -> t+6 收益
date t+2   使用 t+2 -> t+7 收益
...
```

这些收益窗口高度重叠。直接每日复利会让绩效指标语义混乱，Sharpe、annualized_return、max_drawdown 都不能按普通日收益解释。

拷问：

```text
你说这个策略的年化收益是多少，那么你的每期 return 是日收益、5 日收益，还是重叠 5 日收益？
如果是 5 日 forward return，为什么 periods_per_year 还默认 252？
如果每天调仓持有 5 天，组合是否应该有 overlapping sub-portfolios？
如果每 5 天调仓，为什么现在每天都有一条组合收益？
```

修复方向：

1. 明确区分 factor diagnostic 和 tradable backtest。
2. IC / quantile return 可以继续使用 `fwd_ret_5d`。
3. 回测要改成两种口径之一：
   - 非重叠 rebalance：每 5 天调仓一次，使用 5 日收益；
   - overlapping portfolio：每天开一层 5 日持仓，组合收益由多层子组合日收益叠加。
4. `performance_summary` 必须知道 return frequency，而不是默认 252。

这是当前最大硬伤。

### P0：没有真实数据闭环，synthetic 结果不能支撑任何 alpha 叙事

位置：

- `src/quant_lab/data/synthetic.py`
- `src/quant_lab/examples/*.py`

项目文档已经说明 synthetic 只用于工程测试，这是正确的。但从作品角度看，当前所有 demo 都来自模拟数据。

拷问：

```text
你的因子在真实 ETF 或股票上有表现吗？
数据来自哪里？
有没有复权？
有没有处理停牌、退市、幸存者偏差？
样本区间是什么？
为什么 universe 是这几个资产？
```

当前项目回答不了这些问题。

修复方向：

1. 先接 ETF CSV，做真实数据最小闭环。
2. 再接股票横截面，处理 universe、缺失、复权、停牌。
3. 每份报告必须写数据来源、区间、字段、清洗规则、样本量。

### P1：测试覆盖偏“能跑”，不足以证明研究语义正确

位置：

- `tests/test_backtest_modules.py:30-36`
- `tests/test_factor_pipeline.py`

例如 backtest 测试只检查：

```text
有 net_return 列
有 transaction_cost 列
summary 里有 sharpe
```

但没有检查：

- forward return horizon 和回测频率是否一致；
- 非重叠回测是否正确；
- long-short 权重和是否为 0；
- first turnover 定义是否符合预期；
- 成本是否按单边/双边定义；
- 空数据、缺失收益、权重缺失时如何处理；
- 性能指标的年化频率是否正确。

拷问：

```text
你的测试证明了策略正确，还是只证明代码没有报错？
如果我把 fwd_ret_5d 错当日收益，你的测试能抓住吗？
如果 long-short 净敞口不是 0，你的测试能抓住吗？
如果收益 merge 丢了 30% 股票，你的测试会报警吗？
```

修复方向：

1. 加语义测试，不只是列存在测试。
2. 用小型手工 DataFrame 验证每个公式。
3. 对样本丢失、merge 匹配率、权重和、净敞口、turnover 做断言。

## 2. 数据层拷问

当前优点：

- 有标准字段；
- 有 `validate_price_panel`；
- 有 CSV loader；
- 校验了重复 date-symbol、OHLCV 合法性、负价格、负成交量。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| 没有交易日历 | P1 | 不知道缺失日期是节假日、停牌还是数据缺失。 |
| 没有复权口径检查 | P1 | `adj_close` 存在不代表真的复权正确。 |
| 没有 universe / membership | P1 | 无法避免幸存者偏差。 |
| 没有数据质量报告 | P1 | 缺失率、极端值、样本覆盖没有系统输出。 |
| CSV loader 只做字段规范 | P2 | 不处理多源数据、编码、时区、市场代码、复权因子。 |

拷问：

```text
如果某只股票中途退市，你的系统会不会自动把它排除，从而产生幸存者偏差？
如果某天缺了 20% 股票，是市场停牌还是数据坏了？
如果 close 和 adj_close 差异很大，你怎么验证复权？
```

下一步：

- `data/calendar.py`
- `data/quality.py`
- `data/universe.py`
- `data/corporate_actions.py`

## 3. 因子层拷问

当前优点：

- momentum、reversal、volatility、MA ratio、RSI 已覆盖基础技术因子；
- 多数函数使用 `shift`，有避免未来函数意识；
- 有横截面 transform 和教学版 neutralize。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| 因子只有技术类 | P2 | 缺 value、quality、size、liquidity、sentiment。 |
| 没有 factor metadata | P2 | 不记录方向、窗口、依赖字段、是否越大越好。 |
| 没有行业/市值真实暴露 | P1 | neutralize 目前缺真实 exposure 输入。 |
| 没有因子相关性矩阵 | P2 | 多因子组合前不知道冗余度。 |
| 没有因子 decay | P2 | 不知道信号在哪个 horizon 有效。 |

拷问：

```text
mom_20d 越大越好吗？rev_5d 越大越好吗？vol_20d 越大越好吗？
如果两个因子高度相关，你为什么都保留？
如果一个因子只在 5 日 horizon 有效，20 日无效，你怎么解释？
```

下一步：

- `FactorSpec` 或 factor registry；
- 因子方向和依赖字段；
- factor correlation；
- IC by horizon；
- factor decay report。

## 4. 标签和 IC 拷问

当前优点：

- forward return 明确写成 label；
- IC 支持 Spearman / Pearson；
- summary 有 mean、std、t-stat、positive_rate、IR。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| t-stat 没处理自相关 | P1 | 重叠 forward return 下 IC 序列可能自相关，普通 t-stat 偏乐观。 |
| 没有 Newey-West | P1 | 对 overlapping horizon 尤其重要。 |
| 没有 IC decay | P2 | 不能判断信号周期。 |
| 没有分市场状态分析 | P2 | 不知道牛市、熊市、震荡期表现。 |
| 没有多重检验控制 | P1 | 因子越试越多，容易 data snooping。 |

拷问：

```text
你的 RankIC t-stat 在 overlapping 5 日标签下还可靠吗？
你试了 10 个因子，只汇报最好的一个，这是研究还是数据挖掘？
如果 2020-2021 有效，2022-2024 无效，你怎么解释？
```

下一步：

- Newey-West adjusted t-stat；
- IC decay；
- by-year / by-regime IC；
- multiple testing / Deflated Sharpe note。

## 5. 回测和组合拷问

当前优点：

- 已有 long-only、long-short 权重；
- 有 turnover；
- 有 transaction cost；
- 有 portfolio return 和 summary；
- 保留了简单可读的实现。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| forward return 回测口径混乱 | P0 | 最大问题，前面已述。 |
| 没有 rebalance schedule | P1 | 日调仓、周调仓、月调仓没有显式配置。 |
| 没有 execution price | P1 | close-to-close、next-open、VWAP 没区分。 |
| 成本模型过度简化 | P1 | 没区分买卖、佣金、印花税、滑点、冲击。 |
| 没有 benchmark | P1 | 无法判断是否有超额收益。 |
| 没有现金和仓位约束 | P2 | 权重直接生成，缺可交易约束。 |
| 没有 sector / beta / style risk | P1 | long-short 可能只是暴露在某个风险因子上。 |

拷问：

```text
你是信号日收盘后建仓，还是当天收盘成交？
如果用当天 close 生成信号，又用当天 close 成交，有没有不可交易假设？
成本 10 bps 是单边还是双边？
回测相对 SPY / CSI300 有没有 alpha？
long-short 的 beta 是多少？
```

下一步：

- `rebalance.py`
- `execution.py`
- `benchmark.py`
- `constraints.py`
- `attribution.py`

## 6. 风险和绩效拷问

当前优点：

- 有 total return、annualized return、volatility、Sharpe、drawdown；
- 有 VaR、CVaR、beta、tracking error、IR。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| 年化频率固定 252 | P1 | 如果输入是 5 日或周收益，指标错误。 |
| 没有 benchmark return 接入 | P1 | beta、IR 目前没有在 demo 中使用。 |
| 没有 rolling 指标报告 | P2 | 不知道绩效稳定性。 |
| 没有回撤持续时间 | P2 | 只看 max drawdown 不够。 |
| 没有 exposure attribution | P1 | 不知道收益来自 alpha 还是风险暴露。 |

拷问：

```text
你的 annualized_return 用的 return 频率是什么？
你的 Sharpe 是否因为 overlapping return 被高估？
如果收益主要来自市场 beta，你还会说这是 alpha 吗？
```

## 7. 工程结构拷问

当前优点：

- 模块边界清楚；
- 依赖轻；
- 代码可读；
- examples 能跑；
- unittest 能跑；
- 文档相对完整。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| configs 没真正驱动 examples | P2 | `configs/default.json` 存在，但 demo 没读。 |
| 没有 CLI | P2 | 复现实验需要记 Python module 命令。 |
| 没有 experiment tracking | P2 | 参数、结果、版本没有统一记录。 |
| 没有图表 | P2 | 面试展示不够直观。 |
| 没有 CI | P2 | 不能证明每次修改后持续通过。 |

拷问：

```text
如果我给你一个 config，你能一键复现实验吗？
如果你改了 factor 参数，旧结果怎么追踪？
如果我看你的项目 3 分钟，能看到研究图表吗？
```

## 8. 文档和面试展示拷问

当前优点：

- README 清楚说明不是实盘；
- PROJECT_OVERVIEW 说明文件职责；
- 学习路线文档很完整；
- 有课程、论文、开源项目链接。

当前不足：

| 问题 | 严重性 | 说明 |
|---|---|---|
| 缺一份真实研究报告 | P1 | 学习文档多，研究产物少。 |
| 缺图表和结果解释 | P1 | 面试官更想看一个完整 case。 |
| 缺“失败结果”叙事 | P2 | 没有展示你如何质疑策略。 |
| 缺和岗位 JD 对齐的项目摘要 | P2 | 简历表达还可更聚焦。 |

拷问：

```text
如果面试官问“你最重要的发现是什么”，你回答项目结构，还是回答一个研究结论？
如果结果不好，你能不能解释为什么不好？
你能不能展示一页图表，让人 60 秒看懂项目价值？
```

## 9. 当前项目评分

| 维度 | 分数 | 说明 |
|---|---:|---|
| 学习价值 | 8/10 | 结构好，适合边学边改。 |
| 工程清晰度 | 7/10 | 模块清楚，但配置、CLI、实验追踪不足。 |
| 量化研究严谨性 | 4/10 | forward return 回测口径、真实数据、样本外是硬缺口。 |
| 测试严谨性 | 5/10 | 能跑，但语义测试不足。 |
| 面试展示力 | 5/10 | 能讲框架，但缺真实 case 和图表。 |
| 生产可用性 | 2/10 | 当前不是生产系统，也不应该包装成生产系统。 |

## 10. 优先级路线

### 立即修，P0

1. 拆分 `factor_diagnostic_return` 和 `tradable_portfolio_return`。
2. 修正 `fwd_ret_5d` 在回测中的使用：
   - 非重叠 rebalance；
   - 或 overlapping sub-portfolios；
   - 并显式设置 return frequency。
3. 增加相关语义测试。

### 第一轮升级，P1

1. 接入真实 ETF CSV。
2. 输出第一份真实 factor report。
3. 增加 benchmark。
4. 增加样本外切分。
5. 增加 Newey-West t-stat 或至少标注 overlapping t-stat 风险。
6. 增加数据质量报告。

### 第二轮升级，P2

1. 加图表和 HTML/Markdown report。
2. config 驱动 examples。
3. factor registry。
4. factor decay。
5. rolling performance。
6. 简单 CLI。

### 第三轮升级，P3

1. 行业/市值中性化。
2. 股票 universe 和 survivorship control。
3. 多因子组合。
4. walk-forward ML baseline。
5. 和 Qlib/vectorbt 对照实现。

## 11. 最终拷问清单

如果你能回答这些，项目才接近“实习强项目”：

1. 你的数据源是什么，复权怎么保证？
2. universe 怎么定义，是否有幸存者偏差？
3. 因子是否只使用可得历史信息？
4. forward return 是标签还是可交易收益？
5. 5 日 horizon 下，回测收益如何避免重叠复利误用？
6. RankIC t-stat 是否受自相关影响？
7. 分组收益是否单调？
8. turnover 是否会吃掉收益？
9. transaction cost 是单边还是双边？
10. benchmark 是什么？
11. alpha 是否只是 beta / sector / size 暴露？
12. 样本外表现如何？
13. 参数换一组结果是否还稳定？
14. 你试了多少因子，有没有 data snooping？
15. 哪些结果失败了，你如何解释？

## 12. 结论

当前项目的价值在于：

```text
它把量化研究流程拆成了可读、可测、可学习的代码模块。
```

当前项目的短板在于：

```text
它还没有把研究口径、真实数据和回测可信度做到足以支撑“策略有效”的程度。
```

所以，最诚实也最有竞争力的定位是：

```text
这是一个量化研究学习框架 v0.5。
下一步目标不是加更多花哨因子，而是修正回测口径、接入真实数据、补样本外和报告体系。
```
