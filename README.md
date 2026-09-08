# Quant Research Lab

面向量化研究实习、ETF 选股/轮动假设验证和代码化学习的日频研究框架。项目覆盖正式数据、因子研究、账户级回测、公司行为、交易成本、独立账本和发布审计，但**不连接实盘交易**。

当前发布：`v1.1.0-audited`
Python：`3.10-3.13`，发布验证环境为 `3.12`
最终工程结论：`Phase 4A PASSED / BACKTEST TRUSTWORTHY FOR DAILY-BAR RESEARCH`
当前策略结论：`BASELINE NOT SUPPORTED`
历史冻结研究 Holdout：`LOCKED`；2026-09-06 起用户授权的独立每日跟踪会查看 2024 年以后数据，该区间不再是未查看样本。

每日自动更新与固定参数回测已使用独立入口，见 [每日运行说明](docs/DAILY_OPERATIONS.md)。
Windows 任务 `QuantResearchLab-DailyTracking` 每天北京时间 20:30 执行；最新成功结果位置见 `outputs/daily_tracking/latest.json`。

> 工程审计通过只说明这套日频回测可以用于研究，不代表 ETF 动量策略具有可交易的超额收益。

> 当前工作树包含尚未正式发布的 `1.1.1-audited` 公司行为时点修复和 2018-2023
> 内部时间稳健性补全。历史 release `v1.1.0-audited` 保持只读；新版本尚未重新打 tag。

## 项目做了什么

```mermaid
flowchart LR
    A["Tushare raw snapshots"] --> B["Data quality gate"]
    B --> C["Frozen research panel"]
    C --> D["Point-in-time features"]
    D --> E["Eligibility and ranking"]
    E --> F["Signals and target weights"]
    F --> G["t+1 raw-open execution"]
    H["Verified corporate actions"] --> G
    I["Lagged ADV and costs"] --> G
    G --> J["Cash, receivables, positions"]
    J --> K["Raw-close NAV"]
    G --> L["Independent Decimal ledger"]
    K --> M["Benchmarks and audited metrics"]
    L --> M
```

| 阶段 | 能力 | 状态 |
|---|---|---|
| Phase 1B | Tushare 正式数据、TdxQuant 独立核验、raw/processed、离线重建 | PASSED / FROZEN |
| Phase 2A | Signal → Order → Fill → Position/Cash/NAV 账户回测 | PASSED |
| Phase 3A | 10 只 ETF 长历史 Research Dataset 和 Data Gate | PASSED / FROZEN |
| Phase 3B | ETF 横截面动量 + 趋势过滤 baseline | ENGINEERING PASSED |
| Phase 4A | 未来函数、公司行为、费用、流动性、独立账本审计 | PASSED |

## 冻结身份

| 项目 | 标识 |
|---|---|
| Phase 3A Dataset ID | `38cc7be1392c33c1` |
| Phase 3A Content hash | `38cc7be1392c33c1eb551e83c705ebf663f91da5464149e81fba192b9a36d45e` |
| Development | `development-13eca0bbf74d2412` |
| Validation | `validation-58e510b2271a9cee` |
| Engine | `1.1.0-audited` |
| 最大策略输出日期 | `2023-12-29` |

机器可读清单见 [release manifest](release/v1.1.0-audited/manifest.json)。

## 冻结结果

![Phase 4A performance summary](docs/assets/phase4a-performance-summary.png)

| Split | Strategy | 510300 | Dynamic equal weight | Sharpe | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Development 2018-2021 | 36.43% | 22.11% | 67.85% | 0.486 | -22.86% |
| Validation 2022-2023 | -14.23% | -22.48% | -9.01% | -0.171 | -27.38% |

这些数字用于证明研究结论可追溯。Validation 表现、成本敏感性和基准比较不支持把当前 baseline 表述为有效策略，因此结论保持 `BASELINE NOT SUPPORTED`。

## 未发布的内部稳健性补全

在不打开 Holdout 的前提下，项目已经补充连续 2018-2023 路径、12/24/36 月滚动、
每月新起点 1/2/3 年、扩展窗口、市场捕获率、现金基准、leave-one-out universe 和
次日 VWAP 对照。当前仅把 `low_volatility_rotation` 视为候选，不宣称最终有效。

详见 [内部时间稳健性结果](docs/research/INTERNAL_TIME_ROBUSTNESS_RESULTS.md)。

## Quick Start

在 Windows PowerShell 中：

```powershell
cd D:\code\quant-research-lab
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
powershell -ExecutionPolicy Bypass -File scripts\test.ps1 `
  -PythonExe .venv\Scripts\python.exe
powershell -ExecutionPolicy Bypass -File scripts\run_demo.ps1 `
  -PythonExe .venv\Scripts\python.exe
```

`run_demo.ps1` 默认只跑固定 seed 的 synthetic momentum smoke，不需要正式数据，也不能被解释为投资结果。运行全部教学 Demo：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_demo.ps1 `
  -PythonExe .venv\Scripts\python.exe `
  -All
```

完整发布门禁：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify_release.ps1 `
  -PythonExe .venv\Scripts\python.exe `
  -RequireLocalAudit
```

## 冻结实验离线复现

正式行情数据不进入 Git。项目所有者在本机保留 Phase 3A raw/processed 数据和冻结输出后，可以断网重跑 Development/Validation：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\reproduce_phase4a.ps1 `
  -PythonExe .venv\Scripts\python.exe
```

该命令会：

1. 移除子进程中的 `TUSHARE_TOKEN`；
2. 安装 socket 网络阻断器；
3. 在新的 ignored 目录重新生成两段实验；
4. 对比 experiment ID 和逐文件目录 hash；
5. 要求 `network_attempts = 0`。

普通 clone 可以运行单元测试和 synthetic Demo；复现正式实验需要自行重建相同 dataset，或获得符合数据许可的本地 snapshot。

## 关键研究口径

- 信号时点：`t` 日收盘后。
- 成交时点：`t+1` 交易日 `raw_open`。
- 估值：`raw_close`，账户权益为 `cash + receivables + market value`。
- 因子：只能使用信号时点已经可知的信息。
- 流动性：使用截至 `t` 日的 20 日平均成交量，不能使用 `t+1` 全日成交量。
- baseline 成本：佣金 3 bps、双向滑点 5 bps，其他费用为研究假设 0。
- 公司行为：现金分红进入应收/现金；拆分、合并按已核验证据调整份额。
- Benchmark：510300 Buy-and-Hold 主基准；动态可用 ETF 等权为次基准。
- 研究切分：Development、Validation 和锁定 Holdout 严格分离。

## 目录

```text
configs/                  冻结数据与策略配置
src/quant_lab/data/       数据源、标准化、质量门禁与 lineage
src/quant_lab/factors/    收益、动量、波动率等因子
src/quant_lab/research/   特征、eligibility、实验编排
src/quant_lab/backtest/   订单、成交、费用、公司行为和账户引擎
src/quant_lab/audit/      未来函数扫描、独立账本和指标复算
tests/                    单元、golden、fault-injection 测试
scripts/                  下载、审计、复现和一键发布入口
artifacts/                仅少量审计证据进入 Git
release/                  版本清单和发布说明
data/                     本地正式数据，不进入 Git
outputs/                  实验输出，不进入 Git
```

更完整的模块和数据流见 [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md)。

## 已知限制

- 仅面向日频研究，不模拟盘口、排队、涨跌停成交概率或日内冲击。
- 研究 universe 是预先声明的 10 只 ETF，不能代表完整可投资市场，仍存在 universe 选择风险。
- Tushare、TdxQuant 和交易所公告各自受数据许可与可用性约束。
- 容量和滑点是研究模型，不是实盘成交保证。
- Holdout 保持锁定；没有为了展示效果打开或反复调参。
- 当前策略 baseline 不成立，项目价值主要来自可审计研究流程和工程实现。

## 学习与面试入口

- [代码优先学习系统](docs/QUANT_CODE_FIRST_LEARNING_SYSTEM.md)
- [Phase 2A 账户回测设计](docs/PHASE2A_ACCOUNT_BACKTEST_DESIGN.md)
- [Phase 3A Research Data 设计](docs/PHASE3A_RESEARCH_DATA_DESIGN.md)
- [Phase 4A 学习文档](docs/phase4a/05_项目复盘与面试表达.md)
- [版本变更](CHANGELOG.md)

面试时应明确区分：数据可信、回测可信、策略有效是三个不同命题。本项目证明前两个工程命题，不声称第三个命题成立。
