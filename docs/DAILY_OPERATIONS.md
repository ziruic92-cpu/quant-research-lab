# 自动更新与每日回测

## 已启用的任务

Windows 任务名：`QuantResearchLab-DailyTracking`。
每天北京时间 20:30 执行；错过计划时间后补跑，失败每隔 20 分钟重试，最多 3 次。
同一任务不会同时启动两个实例。使用当前用户登录会话，不需要打开 Codex 或 PowerShell。
电脑必须开机、联网、用户保持登录；锁屏可以运行，关机时不能执行。未启用自动唤醒。
其他项目的 `QuantDailyUpdate` 不做修改。

## 每次执行的内容

1. 从 Windows User 环境向子进程加载凭据，不打印、不写入项目文件。
2. 使用正式交易日历和北京时间 20 点发布截止策略，确定应更新到哪一天。
3. 10 只原定 ETF，从独立 daily 分支的最新日期接续，并重查最近 5 个交易日。
4. 校验来源、重复键、价格、日期完整性和历史修订，原始响应只读保存。
5. 成功发布新的数据 hash 后，自动运行原参数 ETF 动量与趋势过滤策略。
6. 公司行为、成本、t+1 raw open、独立 Decimal 账本和基准仍按原账户逻辑执行。
7. 保存完整历史净值、订单、成交、目标权重、基准、指标和报告。

每日跟踪只运行一个已固定 baseline，不自动优化参数，也不自动轮流选择表现最好的策略。
回测从 2018 年连续运行到最新已发布交易日，不是延续以前分段重置账户的结果。
首段仍有原配置规定的因子历史准备期和基准流动性准备期。

## 查看结果

- `outputs/daily/last_run.json`：最近一次运行是否成功。
- `outputs/daily/<run_id>/report.md`：该次运行的数据日期、状态和回测目录。
- `outputs/daily_tracking/latest.json`：最近成功回测目录、起止日期、数据和代码 hash。
- 对应目录下的 `report.md`、`performance.json`、`nav_daily.csv`：回测报告、指标、净值。
- `data/daily/etf_tracking_v1/latest.json`：最近成功发布的数据身份。

**先看 last_run，再看 latest。** 失败时保留上一次成功结果，不会把旧结果标成当日成功。
同一数据、代码、事件簿和策略参数重复执行会验证并复用同一个结果，不会无故沿用旧数据的回测。

## 手动运行与管理

在项目目录执行一次完整更新与回测：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_daily.ps1 -Execute
```

查看定时任务：

```powershell
Get-ScheduledTaskInfo -TaskName QuantResearchLab-DailyTracking
```

暂停或恢复：

```powershell
Disable-ScheduledTask -TaskName QuantResearchLab-DailyTracking
Enable-ScheduledTask -TaskName QuantResearchLab-DailyTracking
```

重建计划任务使用 `scripts/install_daily_task.ps1`。Python 路径默认为当前已验证的
`D:\python\python.exe`，未安装新依赖。更换电脑时需显式传入正确的 `-PythonExe`。

## 数据与研究边界

用户于 2026-09-06 授权固定参数策略查看最新数据。2024 年以后的这段样本现在属于
**已观察的日常跟踪区间**，不可再声称是未查看的最终 Holdout。
旧研究入口仍执行原分段保护；冻结数据集、旧实验和原事件簿不覆盖。

独立 daily 分支使用已通过 Data Gate 的冻结面板作为种子；历史已审计缺口继承种子，
新增日期不自动放宽。离线重建需要保留冻结种子及其清单，并重放 daily raw 与 lineage。
种子保存只读，daily 使用固定首日复权尺度，收益计算不受单一尺度常数影响。

新增现金分红由 [Tushare fund_div](https://tushare.pro/document/2?doc_id=120) 的正式实施记录提供
登记日、除息日、派息日和每份金额，证据单独保存在 `data/daily/corporate_action_evidence`。
仅在金额能解释复权变化的源数据精度范围内自动接受。复权因子四位小数、价格 0.001 元
是本适配器的精度假设；不适用的精度或新拆并、停牌缺口、不明确事件必须人工核验，不能自动猜测。
现金分红不变成账户份额；未知事件会阻断回测但保留已经通过校验的数据。

当前只提供文件报告与任务状态，不发送外部消息。网络中断、供应商历史修订、凭据不可用、
证据不充分或磁盘故障均可能导致失败。进程被强杀留下的 `update.lock` 需先确认无进程再处理，
不能为了让任务看起来成功而跳过数据和账户门禁。
