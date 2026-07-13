# 量化项目代码驱动学习系统

适用对象：已经有基础金融知识、了解量化大致流程、想通过 `quant-research-lab` 学项目经验并准备量化/金融科技/数据研究实习的人。
核心原则：不要先系统刷完所有课程再动手。用代码闭环倒逼学习，用研究报告倒逼表达。

## 0. 总判断

你现在最应该做的不是继续泛泛学习“量化是什么”，而是把自己训练成能完成下面任务的人：

```text
拿到一份市场数据
-> 清洗成标准面板
-> 构造一个因子
-> 生成未来收益标签
-> 检查未来函数和数据泄漏
-> 做 RankIC / 分组收益 / 换手 / 覆盖率分析
-> 构建组合权重
-> 扣交易成本
-> 输出绩效和风险指标
-> 写出可信的研究结论
```

这正好对应当前项目：

```text
D:\code\quant-research-lab
```

当前项目不是实盘系统，也不是为了证明某个策略能赚钱。它是你的量化研究训练场。

## 1. 你要成为哪类候选人

量化相关实习大致可以分成几类。你现在这个项目最适合服务前两类，也能兼顾第三类。

| 方向 | 实习中通常做什么 | 你要展示什么 |
|---|---|---|
| Quant Research / Strategy Research | 找信号、做统计检验、建模型、写研究结论 | 因子研究流程、统计严谨性、避免回测过拟合 |
| Quant Developer / Research Engineer | 搭数据管道、回测框架、实验工具、报告系统 | Python 工程能力、模块边界、测试、可复现 |
| Data / ML for Finance | 处理另类数据、训练模型、验证预测效果 | 标签构造、时间切分、特征工程、样本外评估 |
| Portfolio / Risk | 组合构建、风险暴露、绩效归因 | 权重、风险指标、benchmark、回撤、成本 |

你最终要能在面试里说清楚：

```text
我不是只调库跑了个收益曲线，而是搭了一个可复现的研究框架。
它覆盖数据校验、因子构造、forward return label、RankIC、分组收益、组合构建、交易成本、绩效风险和报告输出。
我重点检查了未来函数、标签泄漏、交易成本、换手率和回测过拟合。
```

## 2. 学习总路线

完整路线分成 5 层。

```text
第 1 层：研究闭环
第 2 层：因子研究
第 3 层：回测与组合
第 4 层：真实数据与稳健性
第 5 层：开源框架对照与实习作品包装
```

不要按“金融数学 -> 统计 -> Python -> 机器学习 -> 量化”这种教材顺序学。那样太慢。你应该按项目调用链学：

```text
examples
-> data
-> factors
-> analysis
-> backtest
-> risk
-> report
```

## 3. 每天固定学习循环

每天只做一个小闭环。

```text
1. 跑一个命令
2. 读一条调用链
3. 改一个参数或一个小函数
4. 跑测试
5. 写 5-10 行研究结论
```

每天结束时必须写清楚：

```text
今天研究问题是什么？
我读了哪些代码？
我改了什么？
结果变了吗？
结果可信吗？
有什么风险？
如果面试官问，我怎么解释？
```

建议把每日记录放到：

```text
D:\code\quant-research-lab\docs\study_sessions\
```

## 4. 第一阶段：7 天吃透最小闭环

目标：你能不看提示，解释从价格数据到 RankIC 和回测结果的全过程。

### Day 1：从 example 看完整闭环

先跑：

```powershell
cd D:\code\quant-research-lab
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m quant_lab.examples.momentum_smoke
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

今天只回答一个问题：

```text
这个项目如何从价格数据得到一个 momentum 因子，并验证它和未来收益是否有排序关系？
```

必须掌握：

- `mom_20d` 是过去收益，不是未来收益；
- `fwd_ret_5d` 是标签，不是信号；
- RankIC 是横截面排序相关；
- top quantile portfolio 是因子检验后的组合诊断；
- 交易成本会把 gross return 压成 net return。

产出：

```text
用 8 行话解释 momentum_smoke.py 的研究流程。
```

### Day 2：数据为什么要先校验

跑：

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

今天只回答：

```text
为什么量化项目第一步不是建模，而是数据校验？
```

必须掌握：

- 标准行情面板至少要有 `date, symbol, open, high, low, close, adj_close, volume, amount`；
- `date-symbol` 不能重复；
- high / low 不合法会污染收益率；
- 原始数据只读，处理后数据另存；
- 数据错误比模型错误更隐蔽。

小改动：

```text
故意制造一行重复 date-symbol，确认测试会失败。
```

产出：

```text
写一段“我如何保证输入数据质量”的面试回答。
```

### Day 3：收益率、动量、反转和波动率

跑：

```powershell
python -m unittest tests.test_technical_factors -v
```

读：

```text
src/quant_lab/factors/technical.py
src/quant_lab/factors/library.py
tests/test_technical_factors.py
```

重点函数：

```python
add_simple_returns
add_log_returns
add_momentum_factor
add_reversal_factor
add_volatility_factor
add_moving_average_ratio
add_rsi_factor
```

今天只回答：

```text
每个因子到底用了哪些历史信息？有没有用到未来价格？
```

小实验：

把 momentum lookback 从 20 改为 60，比较输出：

```text
rank_ic_mean
t_stat
total_return
max_drawdown
mean_turnover
```

产出：

```text
写一个小表：lookback=20 vs 60 的结果和解释。
```

### Day 4：forward return label 和未来函数

跑：

```powershell
python -m unittest tests.test_factor_pipeline -v
```

读：

```text
src/quant_lab/analysis/factor.py
```

今天只回答：

```text
为什么 future return 可以作为 label，但不能作为 signal？
```

必须掌握：

- `fwd_ret_5d[t] = price[t+5] / price[t] - 1`；
- 标签用于评价和训练；
- 因子只能使用 `t` 日及以前的信息；
- 如果构造因子时混入 `fwd_ret_5d`，就是未来函数；
- 时间序列任务不能随机 K-fold。

产出：

```text
画出 t-20, t-1, t, t+5 的时间线，并标明哪些信息可用、哪些不可用。
```

### Day 5：RankIC 和分组收益

跑：

```powershell
python -m quant_lab.examples.factor_research_demo
```

读：

```text
src/quant_lab/analysis/ic.py
src/quant_lab/analysis/quantile.py
src/quant_lab/analysis/report.py
```

今天只回答：

```text
为什么不能只看回测收益，还要先看因子检验？
```

必须掌握：

- Pearson IC 看线性相关；
- Spearman IC / RankIC 看排序相关；
- t-stat 衡量均值是否稳定；
- positive rate 看方向一致性；
- quantile return 看单调性；
- top-bottom spread 看强弱组合差异。

产出：

```text
选 3 个因子，比较 RankIC 均值、t-stat、positive_rate，判断哪个更值得继续研究。
```

### Day 6：换手率、覆盖率和交易成本

跑：

```powershell
python -m unittest tests.test_analysis_modules -v
```

读：

```text
src/quant_lab/analysis/turnover.py
src/quant_lab/backtest/costs.py
```

今天只回答：

```text
为什么一个 RankIC 看起来不错的因子，交易后可能没有价值？
```

必须掌握：

- coverage 太低说明因子样本不足；
- turnover 太高说明组合频繁换仓；
- 成本和换手直接相关；
- 高频换手会让纸面 alpha 消失；
- 因子稳定性比单次收益更重要。

小实验：

把 `transaction_cost_bps` 从 10 改到 30 或 50。

产出：

```text
写一段“为什么我在报告里必须展示换手率和交易成本”的解释。
```

### Day 7：组合权重和回测引擎

跑：

```powershell
python -m quant_lab.examples.backtest_demo
```

读：

```text
src/quant_lab/backtest/weights.py
src/quant_lab/backtest/portfolio.py
src/quant_lab/backtest/engine.py
src/quant_lab/backtest/performance.py
```

今天只回答：

```text
因子分数如何变成组合收益？
```

必须掌握：

- top quantile long-only；
- long-short；
- equal weight；
- gross return；
- transaction cost；
- net return；
- NAV；
- Sharpe；
- max drawdown。

产出：

```text
用 10 行话解释 run_factor_backtest 的完整过程。
```

## 5. 第二阶段：第 2-4 周，把 synthetic 换成真实数据

目标：把工程闭环迁移到真实 ETF 或股票数据上。

### 第 2 周：ETF 真实数据版

建议先用 ETF，不要一上来做全 A 股。原因：

- 标的少；
- 数据更干净；
- 更容易看懂资产逻辑；
- 更适合练习回测边界。

推荐 universe：

```text
SPY, QQQ, IWM, TLT, GLD
```

任务：

1. 准备真实行情 CSV；
2. 用 `load_price_panel_csv` 读入；
3. 通过 `validate_price_panel`；
4. 复用 `build_factor_panel`；
5. 复用 `make_factor_report`；
6. 复用 `run_factor_backtest`；
7. 写第一份真实数据研究报告。

报告结构：

```text
研究问题：ETF 动量是否有排序预测能力？
数据范围：起止日期、标的列表、频率
因子定义：mom_20d, mom_60d
标签定义：fwd_ret_5d, fwd_ret_20d
检验方法：RankIC, quantile return, turnover
回测设置：top quantile, equal weight, cost bps
结果：表格和关键指标
风险：样本少、ETF 不是股票横截面、成本简化、没有样本外
结论：是否值得进入下一轮研究
```

### 第 3 周：股票横截面版

目标：从 5 个 ETF 扩展到 50-300 个股票。

新增关注：

- 停牌 / 缺失数据；
- survivorship bias；
- 调整后价格；
- 行业暴露；
- 市值暴露；
- 极端值；
- universe selection；
- rebalance frequency。

你要开始使用：

```text
src/quant_lab/factors/transform.py
src/quant_lab/factors/neutralize.py
```

研究问题：

```text
动量因子在股票横截面中是否比 ETF 横截面更有意义？
```

产出：

```text
股票横截面 momentum / reversal / volatility 三因子对比报告。
```

### 第 4 周：稳健性和反过拟合

目标：你不再满足于“跑出一个结果”，而是学会质疑结果。

必须做：

- 参数敏感性：lookback 20/60/120；
- horizon 敏感性：5/10/20；
- 成本敏感性：10/30/50 bps；
- 样本切分：前半段 / 后半段；
- 牛熊市场切分；
- 去极值前后对比；
- 中性化前后对比；
- 换手和收益关系；
- 单因子 vs 多因子。

产出：

```text
一份“为什么我的回测不一定可信”的反思报告。
```

这份报告比漂亮收益曲线更能体现研究能力。

## 6. 第 5-8 周：对照开源框架

你不应该一开始照搬大框架。先写自己的小框架，理解每个环节，再对照成熟项目。

### Qlib

学习重点：

- 数据处理；
- alpha research；
- ML pipeline；
- experiment workflow；
- backtest；
- model + dataset + recorder 的组织方式。

你要问：

```text
Qlib 的 workflow 和我的 data/factors/analysis/backtest 分层有什么相似和不同？
```

不要一开始把项目迁移到 Qlib。你应该先读它的结构，然后把好的思想迁回自己的项目。

### Alphalens / QuantRocket lectures

学习重点：

- factor tear sheet；
- IC；
- quantile return；
- turnover；
- factor decay；
- 分组解释。

你要问：

```text
我的 make_factor_report 距离 Alphalens tear sheet 还缺什么？
```

下一步可补：

- IC 时间序列图；
- IC 分布图；
- quantile cumulative return；
- turnover by quantile；
- factor autocorrelation；
- HTML report。

### vectorbt

学习重点：

- pandas / NumPy 风格；
- 快速参数扫描；
- Portfolio 对象；
- transaction fees；
- drawdown 和 statistics。

你要问：

```text
我的 backtest_demo 是否可以用 vectorbt 快速交叉验证？
```

### Backtrader / Zipline / LEAN

这些偏事件驱动或更接近交易系统。

学习重点：

- Strategy；
- broker / order / fill；
- slippage；
- commission；
- data feed；
- event loop；
- live trading boundary。

你当前不需要马上实现这些。你只需要知道：

```text
我的项目是 research backtest，不是 event-driven execution simulator。
```

### QuantConnect LEAN

LEAN 更接近完整生产级算法交易引擎。它可以研究、回测、优化、实盘，但复杂度远高于你的当前项目。

你要学的是边界感：

```text
研究框架负责发现和验证信号；
交易引擎负责订单、撮合、风险控制、部署和监控。
```

## 7. 必学资料路径

### 主线课程

1. Georgia Tech CS7646 Machine Learning for Trading
   用途：建立从数据、市场模拟、策略、ML 到项目作业的主骨架。
   学法：不要全看完再写代码。每看一节，就回到项目里找对应文件。

2. QuantRocket / Alphalens factor analysis lectures
   用途：理解行业化因子检验格式。
   学法：重点看 tear sheet 的每个图和表在回答什么问题。

3. Qlib documentation
   用途：理解 AI quant 平台如何组织数据、模型、回测和实验。
   学法：先读 workflow，不要急着迁移代码。

### 经典论文

| 论文 | 你要学什么 | 项目对应 |
|---|---|---|
| Fama-French 1993 | 市场、规模、价值因子；风险暴露 | `risk/metrics.py`, future factor exposure |
| Jegadeesh-Titman 1993 | 动量因子的经典来源 | `add_momentum_factor` |
| Bailey / Lopez de Prado DSR | 回测过拟合、Sharpe 膨胀 | `performance_summary` 后续增强 |
| Advances in Financial ML CV chapter | 金融时间序列不能普通 K-fold | 后续 walk-forward / purged CV |

读论文时不要追求一次看懂全文。每篇只输出四件事：

```text
它研究什么问题？
它的数据和样本是什么？
它的方法怎么映射到我的代码？
它提醒我避免什么坑？
```

## 8. 知识树：学到什么程度才够

### Python / pandas

必须会：

- `groupby("symbol")` 做时间序列计算；
- `groupby("date")` 做横截面计算；
- `shift` 防未来函数；
- `rolling` 做历史窗口；
- `merge` 对齐权重和收益；
- `pivot_table` 算 holdings；
- `qcut` 做分组；
- `corr(method="spearman")` 算 RankIC；
- `to_csv` 保存报告表。

项目对应：

```text
data/
factors/
analysis/
backtest/
```

### 金融市场

必须会解释：

- adjusted close；
- return；
- volatility；
- turnover；
- transaction cost；
- long-only；
- long-short；
- benchmark；
- drawdown；
- Sharpe；
- exposure；
- rebalance。

### 统计

必须会解释：

- mean；
- std；
- correlation；
- rank correlation；
- t-stat；
- sample size；
- overfitting；
- multiple testing；
- in-sample / out-of-sample；
- non-normal returns。

### 机器学习

暂时只需要掌握：

- feature；
- label；
- train / validation / test；
- time split；
- leakage；
- walk-forward；
- baseline；
- model evaluation。

不要现在就沉迷深度学习。金融 ML 的难点不是模型结构，而是标签、样本、泄漏、非平稳和过拟合。

## 9. 每周交付物

### Week 1

交付：

```text
最小闭环解释文档
momentum 因子手工计算说明
RankIC 解释
回测流程解释
```

面试表达：

```text
我能从零解释一个因子研究闭环。
```

### Week 2

交付：

```text
ETF 真实数据版 factor report
ETF 真实数据版 backtest report
```

面试表达：

```text
我把 synthetic 数据迁移到了真实 ETF 数据，并比较了动量、反转和波动率因子。
```

### Week 3

交付：

```text
股票横截面多因子报告
因子 transform / neutralize 对比
```

面试表达：

```text
我知道因子可能受到极端值、行业、市值和覆盖率影响，所以加入了横截面处理和中性化。
```

### Week 4

交付：

```text
稳健性报告
参数敏感性报告
样本外报告
```

面试表达：

```text
我没有只报告最好结果，而是检查了参数、样本区间、交易成本和换手率对结果的影响。
```

### Week 5-8

交付：

```text
开源框架对照笔记
项目架构升级清单
简历项目描述
面试讲解稿
```

面试表达：

```text
我对照过 Qlib、Alphalens、vectorbt 和 LEAN，知道自己的项目属于研究框架，不是生产交易系统。
```

## 10. 简历项目应该怎么写

不要写：

```text
使用 Python 实现量化交易策略，收益率 xx%，Sharpe xx。
```

更好的写法：

```text
搭建本地量化研究框架，覆盖行情数据校验、技术因子构造、forward return label、RankIC/分组收益分析、组合权重生成、交易成本扣除、绩效风险评估和本地报告输出；使用 unittest 验证因子计算、标签对齐、回测成本和核心指标，重点控制未来函数、数据泄漏、换手成本和回测过拟合风险。
```

如果后续接入真实数据，可以加：

```text
基于 ETF / 股票日频数据复现 momentum、reversal、volatility 等基础因子研究，输出 RankIC、t-stat、quantile spread、turnover、max drawdown 等指标，并进行参数敏感性和样本外检验。
```

## 11. 面试官可能怎么问

### Q1：你的 momentum 因子怎么定义？

回答结构：

```text
我用过去 lookback 窗口的收益作为动量信号，并设置 skip 避免使用可能不可交易的当日收盘信息。
代码里按 symbol 分组，用 shift 保证只使用历史价格。
```

对应代码：

```text
src/quant_lab/factors/technical.py
```

### Q2：你怎么避免未来函数？

回答结构：

```text
因子构造只用 t 日及以前数据；forward return 明确作为 label，不进入因子构造；时间序列计算按 symbol 排序后 shift；测试中手工验证 momentum 使用的是过去价格。
```

对应代码：

```text
src/quant_lab/analysis/factor.py
tests/test_factor_pipeline.py
```

### Q3：为什么用 RankIC？

回答结构：

```text
因子常用于横截面排序，不一定要求线性关系。RankIC 用 Spearman correlation 衡量因子排序和未来收益排序之间的关系，比普通 Pearson IC 更适合评价选股排序能力。
```

对应代码：

```text
src/quant_lab/analysis/ic.py
```

### Q4：为什么不能只看回测收益？

回答结构：

```text
回测收益容易受参数选择、样本区间、交易成本和过拟合影响。我会先看 IC、t-stat、分组收益、覆盖率、换手率，再看成本后的组合表现。
```

对应代码：

```text
src/quant_lab/analysis/quantile.py
src/quant_lab/analysis/turnover.py
src/quant_lab/backtest/costs.py
```

### Q5：你的项目和 Qlib / vectorbt / LEAN 有什么区别？

回答结构：

```text
我的项目是学习和研究框架，强调每个环节透明可解释；Qlib 是更完整的 AI quant 平台；vectorbt 更适合快速向量化回测和参数扫描；LEAN 是更接近生产级的算法交易引擎。我的目标不是替代它们，而是先理解底层研究流程，再对照成熟框架补能力。
```

## 12. 最容易犯的错误

1. 只看收益曲线，不看 IC 和分组收益。
2. 用未来收益构造信号。
3. 随机切分金融时间序列。
4. 不扣交易成本。
5. 不看换手率。
6. 不检查 coverage。
7. 参数试很多次，只报告最好的。
8. synthetic 数据跑通后误以为策略有效。
9. 直接照搬 Qlib，不理解数据和标签。
10. 简历只写收益，不写研究纪律。

## 13. 推荐资料和用途

### 课程与教程

| 资料 | 用途 | 链接 |
|---|---|---|
| Georgia Tech CS7646 Machine Learning for Trading | 项目式学习金融数据、市场模拟、ML trading | [official page](https://omscs.gatech.edu/cs-7646-machine-learning-trading) |
| CS7646 2026 syllabus | 了解课程把 ML、数据分析、金融市场和策略开发结合起来的方式 | [syllabus PDF](https://syllabus.gatech.edu/sites/default/files/2026-04/CS7646_4.pdf) |
| QuantRocket Alphalens lecture | 学因子 tear sheet 和因子检验解释 | [Factor Analysis with Alphalens](https://www.quantrocket.com/codeload/quant-finance-lectures/quant_finance_lectures/Lecture38-Factor-Analysis-with-Alphalens.ipynb.html) |
| QuantRocket Factor Risk Exposure | 学风险暴露和因子模型解释 | [Factor Risk Exposure](https://www.quantrocket.com/codeload/quant-finance-lectures/quant_finance_lectures/Lecture34-Factor-Risk-Exposure.ipynb.html) |

### 开源项目

| 项目 | 学什么 | 链接 |
|---|---|---|
| Microsoft Qlib | AI quant workflow、数据、模型、回测和实验管理 | [GitHub](https://github.com/microsoft/qlib), [Docs](https://qlib.readthedocs.io/) |
| QuantConnect LEAN | 生产级算法交易引擎、回测、实盘、数据源和券商边界 | [Docs](https://www.quantconnect.com/docs/v2/lean-engine/getting-started), [GitHub](https://github.com/quantconnect/lean) |
| vectorbt | pandas/NumPy 向量化回测、Portfolio、快速参数扫描 | [Docs](https://vectorbt.dev/), [Portfolio API](https://vectorbt.dev/api/portfolio/base/) |
| Backtrader | event-driven backtest、Strategy、Indicators、Analyzers | [Docs](https://www.backtrader.com/docu/), [GitHub](https://github.com/mementum/backtrader) |
| Zipline Reloaded | Pythonic event-driven backtesting，理解 Quantopian 系框架 | [Docs](https://zipline.ml4trading.io/beginner-tutorial), [GitHub](https://github.com/stefan-jansen/zipline-reloaded) |

### 经典论文和数据

| 资料 | 用途 | 链接 |
|---|---|---|
| Fama-French 1993 | size/value/market factor 经典基础 | [RePEc](https://ideas.repec.org/a/eee/jfinec/v33y1993i1p3-56.html) |
| Kenneth French Data Library | 获取 Fama-French 因子和组合数据 | [Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) |
| Jegadeesh-Titman 1993 | momentum 因子经典来源 | [RePEc](https://ideas.repec.org/a/bla/jfinan/v48y1993i1p65-91.html) |
| Bailey / Lopez de Prado DSR | 回测过拟合、Sharpe 膨胀、多重检验 | [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551) |
| Advances in Financial ML Chapter 7 | 为什么金融 ML 不能普通交叉验证 | [O'Reilly preview](https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c07.xhtml) |

### 实习岗位参考

| 来源 | 对你的启发 | 链接 |
|---|---|---|
| Jane Street Quant Research | 实习项目强调市场信号、数据分析、模型测试和代码实现 | [Quantitative Research](https://www.janestreet.com/quantitative-research/) |
| Two Sigma Internships | 强调用量化技术找数据模式并系统测试理论 | [Internships](https://www.twosigma.com/careers/internships/) |
| Citadel Securities Quant Research Intern | 强调建模、回测、实现交易信号、统计分析 | [Intern role](https://www.citadelsecurities.com/careers/details/quantitative-research-analyst-intern-bs-ms-australia/) |
| Optiver Quant Research Internship | 强调假设检验、事件级市场数据、噪声、 regime shift、生产约束 | [Research internship](https://www.optiver.com/join-us/students/internships/research/) |

## 14. 你的学习验收标准

不要用“我看完了多少课”衡量进度。用下面标准。

### 合格

你能跑通：

```powershell
python -m unittest discover tests -v
python -m quant_lab.examples.momentum_smoke
python -m quant_lab.examples.factor_research_demo
python -m quant_lab.examples.backtest_demo
```

你能解释：

```text
factor, label, RankIC, quantile return, turnover, transaction cost, Sharpe, max drawdown
```

### 较好

你能用真实 ETF 数据复现 synthetic 闭环，并写出第一份研究报告。

### 优秀

你能做参数敏感性、样本外、成本敏感性、中性化前后对比，并主动指出回测局限。

### 实习可讲

你能把项目讲成：

```text
一个以研究严谨性为核心的量化研究框架，而不是一个追求漂亮收益曲线的小策略。
```

## 15. 现在立刻开始的动作

不要再问“我要先学什么”。现在就做：

```powershell
cd D:\code\quant-research-lab
$env:PYTHONPATH='D:\code\quant-research-lab\src'
python -m quant_lab.examples.momentum_smoke
```

然后打开：

```text
D:\code\quant-research-lab\src\quant_lab\examples\momentum_smoke.py
```

写下第一篇学习记录：

```text
docs/study_sessions/day1-momentum-smoke.md
```

模板：

```markdown
# Day 1：Momentum Smoke

## 今天的问题
momentum 因子是否能解释未来 5 日收益排序？

## 我跑了什么
命令：
结果：

## 我读了哪些代码
- examples/momentum_smoke.py
- data/synthetic.py
- factors/technical.py
- analysis/factor.py
- analysis/ic.py
- backtest/portfolio.py

## 我理解了什么

## 我还不懂什么

## 面试表达
```

从今天开始，你的学习不是“看资料”，而是“每天完成一个可复现研究动作”。
