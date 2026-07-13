# 阅读清单

这个清单只保留和项目直接相关的资料。阅读顺序应该服务于项目实现，不要为了“看起来系统”而无限读资料。

## 1. 课程和 Notebook

### Georgia Tech CS7646 Machine Learning for Trading

链接：
https://omscs.gatech.edu/cs-7646-machine-learning-trading

用途：

- 建立机器学习交易项目的整体框架；
- 理解金融数据处理、组合估值、market simulator 和 ML for trading。

优先看：

- financial data in Python；
- computational investing；
- market simulator；
- ML algorithms for trading。

### Quantopian Lecture Series

链接：
https://community.quantopian.com/c/quantopian-lectures

用途：

- 补量化研究流程；
- 理解 factor、portfolio、risk、long-short equity。

优先看：

- Introduction to Research；
- CAPM and Arbitrage Pricing Theory；
- Fundamental Factor Models；
- Portfolio Analysis；
- Factor Risk Exposure；
- Long-Short Equity；
- Factor Analysis with Alphalens。

### QuantRocket Quant Finance Lectures

链接：
https://www.quantrocket.com/code/?repo=quant-finance-lectures

用途：

- 作为 Quantopian 课程的 Python 3 / notebook 参考版本；
- 查看因子分析图表和研究报告结构。

### Factor Analysis with Alphalens

链接：
https://www.quantrocket.com/codeload/quant-finance-lectures/quant_finance_lectures/Lecture38-Factor-Analysis-with-Alphalens.ipynb.html

用途：

- 学习因子分析的标准结构；
- 理解 factor distribution、returns、information、turnover 四类分析。

## 2. 论文和方法资料

### Fama and French (1993)

题目：`Common Risk Factors in the Returns on Stocks and Bonds`

链接：
https://ideas.repec.org/a/eee/jfinec/v33y1993i1p3-56.html

本地 PDF：
`docs/reading_materials/pdf/fama_french_1993_common_risk_factors.pdf`

用途：

- 理解 market、size、value 因子；
- 后续用于美股因子回归和 benchmark 分析。

### Kenneth French Data Library

链接：
https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors.html

用途：

- 获取 Fama-French 因子数据；
- 对策略收益做 CAPM / Fama-French 回归。

建议使用时重新联网访问，因为数据会更新。

### Jegadeesh and Titman (1993)

题目：`Returns to Buying Winners and Selling Losers`

链接：
https://ideas.repec.org/a/bla/jfinan/v48y1993i1p65-91.html

本地 PDF：
`docs/reading_materials/pdf/jegadeesh_titman_1993_momentum.pdf`

用途：

- 理解 momentum 因子的经典来源；
- 对应项目里的动量因子和多空组合。

### Bailey and Lopez de Prado：Deflated Sharpe Ratio

链接：
https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551

本地 PDF：
`docs/reading_materials/pdf/deflated_sharpe_ratio.pdf`

用途：

- 理解为什么回测 Sharpe 可能被多重测试和过拟合夸大；
- 后续用于项目的回测风险说明。

### Lopez de Prado 讲义

链接：
https://www.quantresearch.org/Lectures.htm

用途：

- 学习金融机器学习、交叉验证、组合构建、回测过拟合等高级主题；
- 不建议第一阶段深啃，等 ML alpha 阶段再重点看。

## 3. 框架和工具

### Microsoft Qlib

链接：
https://github.com/microsoft/qlib
https://qlib.readthedocs.io/

本地 HTML：
`docs/reading_materials/html/qlib_docs.html`

用途：

- 后期参考专业量化平台如何组织数据、模型、回测和 workflow；
- 不建议一开始照搬。

### vectorbt

链接：
https://github.com/polakowo/vectorbt

用途：

- 后续用于快速参数实验和向量化回测参考；
- 当前第一版先自己写小框架。

### Alphalens API reference

链接：
https://alphalens.ml4trading.io/api-reference.html

用途：

- 参考行业化因子分析 API；
- 当前项目会先自己实现 mini-Alphalens 的核心功能。
