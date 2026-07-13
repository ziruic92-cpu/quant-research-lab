# Quant Research Lab 项目概览

## 1. 项目定位

`quant-research-lab` 是一个日频 ETF 量化研究与账户回测项目，主要服务三个目标：

1. 把主观选股、趋势、轮动或风控想法翻译成可检验规则；
2. 学习量化研究员从数据到结论的完整工作链；
3. 用可运行代码、测试和审计证据展示量化研究实习所需能力。

项目不是实盘交易系统，不提供交易建议，也不以回测收益作为完成标准。

## 2. 系统边界

```text
正式数据与证据
  -> 标准化和 Data Gate
  -> point-in-time 特征
  -> eligibility / ranking / target
  -> t+1 raw-open 订单执行
  -> 公司行为、费用、流动性
  -> cash / receivable / position / raw-close NAV
  -> 独立账本、benchmark、metrics reconciliation
  -> manifest / hash / freeze record
```

输入边界：日频 OHLCV、成交额、复权因子、交易日历、ETF 元数据和公司行为证据。
输出边界：因子诊断、signals、orders、fills、持仓、现金、NAV、benchmark、metrics 和审计工件。
禁止边界：实盘下单、使用 Holdout 调参、用未来字段生成信号、静默删除数据异常。

## 3. 模块职责

| 模块 | 职责 |
|---|---|
| `quant_lab.data` | provider、raw snapshot、schema、复权、Data Gate、离线重建 |
| `quant_lab.factors` | 时间序列与横截面因子构造 |
| `quant_lab.analysis` | IC/RankIC、分组收益、换手和研究报告 |
| `quant_lab.research` | 特征、eligibility、再平衡、实验身份与输出 |
| `quant_lab.strategies` | ETF 动量与趋势规则，不承担账户记账 |
| `quant_lab.backtest` | order/fill、成本、流动性、公司行为、持仓现金和 NAV |
| `quant_lab.audit` | 静态未来函数扫描、Decimal 参考账本、指标独立复算 |
| `quant_lab.examples` | 教学 Demo 与正式数据入口 |

## 4. 关键接口契约

### 数据

- 唯一键：`date + symbol`。
- `raw_open/raw_close` 用于成交和估值。
- `adj_close` 只用于研究特征，不直接决定账户份额。
- `fund_daily` 是价格主轴；未解释的日期差异阻断 Data Gate。
- raw snapshot 不可变，processed 可以由 raw 离线重建。

### 时间

- `t` 日收盘生成特征、排名和 signal。
- `t+1` 日 raw open 执行。
- `next_open_available` 只能作为事后执行 diagnostics，不能进入 eligibility。
- forward return 只允许作为 label 或事后评价。

### 账户

- 先处理公司行为和应收事件，再卖出、再买入。
- 成交结算原子化，失败不能留下部分现金或持仓修改。
- 现金分红：record-date 冻结 entitlement，ex-date 形成 receivable，pay-date 转 cash。
- 份额事件调整 position/average cost/remaining order，不覆盖 original order quantity。
- `equity = cash + receivables + quantity * raw_close`。

### 审计

- 主账本和 Decimal 参考账本独立实现。
- position 必须完全一致；现金/费用/equity 容差不超过 `0.01 CNY`；NAV 容差不超过 `1e-8`。
- Holdout 起始日为 `2024-01-01`，策略输出必须早于该日。
- 任何 `UNEXPLAINED` 差异或 BLOCKER/CRITICAL 风险都会阻止 `_SUCCESS`。

## 5. 当前冻结研究

策略：横截面 60 日动量、跳过最近 5 日、120 日趋势过滤、周频调仓、最多持有 3 只 ETF。
Development：`2018-01-01` 至 `2021-12-31`。
Validation：`2022-01-01` 至 `2023-12-31`。
Holdout：`2024-01-01` 起锁定。

工程结论是 Phase 4A 通过，研究结论仍为 `BASELINE NOT SUPPORTED`。完整身份和 hash 见 [release/v1.1.0-audited/manifest.json](release/v1.1.0-audited/manifest.json)。

## 6. 复现层级

| 层级 | 是否需要正式数据 | 命令 |
|---|---|---|
| 单元测试 | 否 | `scripts/test.ps1` |
| Synthetic Demo | 否 | `scripts/run_demo.ps1` |
| Portable release gate | 否 | `scripts/verify_release.ps1` |
| 完整本地 audit gate | 是 | `scripts/verify_release.ps1 -RequireLocalAudit` |
| Phase 4A 离线重跑 | 是 | `scripts/reproduce_phase4a.ps1` |

正式数据不提交 Git。发布清单保存 dataset、实验和审计文件的相对路径、大小和 SHA-256，用于在有权访问数据的环境中核对。
