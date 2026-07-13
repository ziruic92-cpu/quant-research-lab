# 系统学习量化的执行路径

这份文档不是资料清单，而是你接下来每天怎么学、怎么读代码、怎么产出实习项目材料的操作手册。它承接已有文档：

- `docs/QUANT_CODE_FIRST_LEARNING_SYSTEM.md`：总学习系统。
- `docs/TWO_WEEK_DEEP_STUDY_PLAN.md`：14 天代码入口。
- `docs/QUANT_PROJECT_GRILL_AUDIT.md`：项目当前缺口和拷问清单。
- `PROJECT_OVERVIEW.md`：每个文件是做什么的。

## 0. 当前定位

现在项目已经不是“空框架”，但也不是成熟策略平台。你要按三个阶段学习：

| 阶段 | 目标 | 产出 |
|---|---|---|
| 第 1 阶段：读懂 synthetic 闭环 | 理解因子研究全流程 | 每日学习记录 + 小表验证 |
| 第 2 阶段：接真实 ETF 数据 | 从工程闭环变成真实研究 case | 第一份 ETF 因子研究报告 |
| 第 3 阶段：扩展股票横截面和稳健性 | 让项目接近实习可讲 | 样本外、成本敏感性、参数敏感性报告 |

不要先刷课。你的主线永远是：

```text
跑代码 -> 读调用链 -> 补概念 -> 改参数 -> 跑测试 -> 写结论
```

## 1. 第 1 周：只吃透一个闭环

### Day 1：最小闭环

命令：

```powershell
cd D:\code\quant-research-lab
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m quant_lab.examples.momentum_smoke
python -m quant_lab.examples.day1_walkthrough
```

读：

```text
src/quant_lab/examples/momentum_smoke.py
src/quant_lab/data/synthetic.py
src/quant_lab/factors/technical.py
src/quant_lab/analysis/factor.py
src/quant_lab/analysis/ic.py
src/quant_lab/backtest/portfolio.py
```

今天必须回答：

```text
mom_20d 是怎么来的？
fwd_ret_5d 是什么？
为什么 fwd_ret_5d 是 label，不是 signal？
为什么现在回测输出 holding_period=5d？
```

产出：

```text
docs/study_sessions/day1-momentum-smoke.md
```

写 5-10 行，不要长篇。

### Day 2：数据校验

命令：

```powershell
python -m unittest tests.test_validation -v
```

读：

```text
src/quant_lab/data/schema.py
src/quant_lab/data/validation.py
src/quant_lab/data/loaders.py
tests/test_validation.py
```

必须回答：

```text
为什么量化项目第一步不是建模，而是数据质量？
date-symbol 重复会造成什么问题？
adj_close 为什么重要？
```

产出：

```text
一段“我如何检查输入数据质量”的面试回答。
```

### Day 3：技术因子

命令：

```powershell
python -m unittest tests.test_technical_factors -v
```

读：

```text
src/quant_lab/factors/technical.py
src/quant_lab/factors/library.py
```

重点函数：

```text
add_momentum_factor
add_reversal_factor
add_volatility_factor
add_moving_average_ratio
add_rsi_factor
```

必须回答：

```text
每个因子用了哪些历史数据？
哪个函数最容易出现未来函数？
为什么 momentum 里要有 skip？
```

小实验：

```text
把 momentum lookback 从 20 改成 60，记录 RankIC 和回测变化。
```

### Day 4：标签和未来函数

命令：

```powershell
python -m unittest tests.test_factor_pipeline -v
```

读：

```text
src/quant_lab/analysis/factor.py
tests/test_factor_pipeline.py
```

必须回答：

```text
price[t+5] / price[t] - 1 为什么可以作为 label？
它为什么不能参与因子构造？
如果 fwd_ret_5d 被当作逐日收益复利，会错在哪里？
```

这是现在项目刚修过的关键点。

### Day 5：IC 和分组收益

命令：

```powershell
python -m quant_lab.examples.factor_research_demo
```

读：

```text
src/quant_lab/analysis/ic.py
src/quant_lab/analysis/quantile.py
src/quant_lab/analysis/report.py
```

必须回答：

```text
RankIC 和普通相关有什么区别？
t-stat 为什么重要？
positive_rate 能说明什么，不能说明什么？
分组收益为什么比单一回测收益更可信？
```

产出：

```text
比较 mom_20d、rev_5d、vol_20d 三个因子，写一个小表。
```

### Day 6：组合和成本

命令：

```powershell
python -m unittest tests.test_backtest_modules -v
```

读：

```text
src/quant_lab/backtest/weights.py
src/quant_lab/backtest/costs.py
src/quant_lab/backtest/portfolio.py
```

必须回答：

```text
因子排序如何变成权重？
turnover 是怎么来的？
transaction_cost_bps 是怎么扣的？
为什么 5 日标签要非重叠调仓？
```

### Day 7：完整复述

命令：

```powershell
python -m unittest discover tests -v
python -m quant_lab.examples.momentum_smoke
python -m quant_lab.examples.factor_research_demo
python -m quant_lab.examples.backtest_demo
```

产出一页总结：

```text
我这个项目现在能做什么？
不能做什么？
最大修复是什么？
下一步为什么要接真实 ETF 数据？
```

## 2. 第 2 周：接真实 ETF 数据

目标：把 synthetic 研究换成真实 ETF。

推荐 universe：

```text
SPY, QQQ, IWM, TLT, GLD
```

你要完成：

1. 准备 CSV，字段满足：

```text
date, symbol, open, high, low, close, adj_close, volume, amount
```

2. 用代码读取：

```python
from quant_lab.data.loaders import load_price_panel_csv

panel = load_price_panel_csv("data/raw/etf_prices.csv")
```

3. 跑同一套流程：

```text
validate -> build_factor_panel -> add_forward_return_label -> make_factor_report -> run_factor_backtest
```

4. 写第一份真实报告：

```text
reports/etf_momentum_report.md
```

报告结构：

```text
研究问题
数据来源和区间
标的列表
因子定义
标签定义
RankIC 结果
分组收益
非重叠持有期回测
成本敏感性
风险和局限
结论
```

## 3. 第 3 周：稳健性

不要急着加 ML。先把一个简单因子研究做扎实。

必须做四组敏感性：

| 类型 | 参数 |
|---|---|
| lookback | 20, 60, 120 |
| horizon | 5, 10, 20 |
| cost | 0, 10, 30, 50 bps |
| sample split | 前半段、后半段、最近一年 |

必须输出：

```text
RankIC by horizon
top-bottom spread by horizon
backtest summary by cost
train/test split summary
```

目标不是找到最好参数，而是证明你知道如何质疑结果。

## 4. 第 4 周：股票横截面

到这里再考虑 A 股或美股股票池。

新增问题：

```text
停牌
退市
复权
行业暴露
市值暴露
幸存者偏差
缺失数据
极端值
```

这周重点用：

```text
src/quant_lab/factors/transform.py
src/quant_lab/factors/neutralize.py
```

产出：

```text
reports/equity_cross_section_factor_report.md
```

## 5. 课程和论文怎么插入

只在代码卡住时补资料。

| 你卡在哪里 | 看什么 |
|---|---|
| 不懂市场数据和回测 | Georgia Tech CS7646 |
| 不懂 IC / 分组收益 | QuantRocket Alphalens lecture |
| 不懂动量因子来源 | Jegadeesh-Titman 1993 |
| 不懂多因子和风险暴露 | Fama-French 1993 |
| 不懂回测过拟合 | Deflated Sharpe Ratio |
| 不懂金融 ML 切分 | Advances in Financial ML Chapter 7 |
| 不懂成熟框架结构 | Qlib docs |

学习规则：

```text
每看一篇资料，只回答：
它解决什么问题？
它提醒我项目哪里还弱？
我能不能在当前代码里实现最小版？
```

## 6. 面试表达路径

第一版表达：

```text
我搭建了一个本地量化研究框架，用 synthetic 数据验证研究闭环，包括数据校验、因子构造、forward return label、RankIC、分组收益、非重叠持有期回测、交易成本和绩效风险指标。
```

第二版表达，接真实 ETF 后：

```text
我把框架迁移到真实 ETF 日频数据，比较 momentum、reversal、volatility 等因子的 RankIC、分组收益、换手和成本后表现，并做了 horizon、lookback、成本和样本切分敏感性分析。
```

第三版表达，接股票横截面后：

```text
我进一步扩展到股票横截面，处理缺失、极端值、覆盖率、行业/市值暴露，并比较中性化前后的因子表现。
```

## 7. 你现在立刻做什么

今天只做这三件事：

```powershell
cd D:\code\quant-research-lab
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m quant_lab.examples.momentum_smoke
python -m unittest tests.test_backtest_modules -v
```

然后读：

```text
src/quant_lab/backtest/portfolio.py
tests/test_backtest_modules.py
docs/QUANT_PROJECT_GRILL_AUDIT.md
```

最后写：

```text
docs/study_sessions/day1-backtest-semantics.md
```

主题：

```text
为什么 fwd_ret_5d 不能被当成逐日收益复利？
这次代码如何修正？
```

你真正开始系统学习量化的标志，不是看完多少课，而是能把这个问题讲清楚。
