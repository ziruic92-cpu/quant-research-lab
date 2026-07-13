# Phase 1B 正式数据管线

## 数据源角色

```text
Tushare primary
-> source-native fund_daily + fund_adj + trade_cal
-> immutable raw snapshots
-> fixed-anchor adjustment
-> processed quality gate
-> atomic publish

TdxQuant -> independent validator
AKShare Eastmoney -> optional cross-check
```

Tushare 失败时不会自动切换数据源。TdxQuant 和 Eastmoney 不能写入或覆盖正式 processed 数据。

## 凭据

Tushare 只从环境变量 `TUSHARE_TOKEN` 读取凭据。源码、配置、日志、异常和 manifest 均不得保存 token 值。配置只描述数据源角色，不包含凭据。

## Raw

Raw 位于：

```text
data/raw/tushare/fund_daily/
data/raw/tushare/fund_adj/
data/raw/tushare/trade_cal/
```

每个快照保留 source-native 字段，包含 `response.csv`、`request.json`、`source_metadata.json`、`checksum.json` 和 `_SUCCESS`。快照按 provider、interface、symbol、区间和响应内容寻址。

## Processed 语义

- `raw_open/raw_high/raw_low/raw_close`：Tushare `fund_daily` 未复权价格，单位元。
- `adj_factor`：Tushare `fund_adj` 官方复权因子。
- `normalized_adj_factor`：`adj_factor[t] / adj_factor[anchor_date]`。
- `adj_*`：`raw_* * normalized_adj_factor`，用于研究信号。
- `volume`：Tushare `vol` 从手乘以 100，转换为份。
- `amount`：Tushare `amount` 从千元乘以 1000，转换为元。
- 默认成交价格：`raw_open[t+1]`；默认信号价格：`adj_close[t]`。

锚定日是数据区间内最后一个行情与复权因子同时存在的交易日，不依赖当前运行日期。行情与因子必须逐日一一匹配，不进行 forward-fill。

## TdxQuant 核验

TdxQuant 使用 `tqcenter.tq.get_market_data`，分别请求 `dividend_type=none/front`。抽样由日期哈希确定，包含首末日期；报告价格绝对和相对差异。TdxQuant 要求本机安装并启动支持 TQ 的通达信终端。`NOT_AVAILABLE` 不能作为 Data Gate PASS。

## 故障隔离

Tushare processed 在主质量门禁通过后发布。Eastmoney optional 失败只写 warning，不删除 `_SUCCESS`，不改变 Tushare dataset 的 PASS 状态。最终 Phase 1B 仍要求 TdxQuant 独立核验通过。

## 运行

```powershell
python -m quant_lab.examples.download_etf_data --config configs/etf_data_phase1b.json --refresh
python -m quant_lab.examples.download_etf_data --config configs/etf_data_phase1b.json --offline --force-rebuild
```

离线命令禁止 provider 调用，所有 request status 必须显示 `source=RAW_SNAPSHOT`、`attempts=0`、`cache_type=RAW_REBUILD`。online 与 offline `content_hash` 必须一致。

## 官方口径来源

- [Tushare ETF 日线行情](https://tushare.pro/document/2?doc_id=127)
- [Tushare ETF 复权因子](https://tushare.pro/document/2?doc_id=199)
- [Tushare 交易日历](https://tushare.pro/document/2?doc_id=26)
- [TdxQuant get_market_data](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html)
