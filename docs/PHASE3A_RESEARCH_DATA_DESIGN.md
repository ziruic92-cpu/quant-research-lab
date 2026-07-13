# Phase 3A Research Data 设计

## 冻结边界

Phase 1B dataset、provider、normalizer、字段语义、复权公式和 Phase 2A 成交语义均不修改。研究数据只复用经过验证的 source-native Tushare 接口与 normalization，写入独立 `data/research/etf_rotation_v1/`。

## Universe 原则

Universe 在看到策略结果前预声明。配置记录 symbol、风险暴露、选择理由和来源；上市日期来自 `fund_basic` 或真实首条行情，不伪造。动态 eligibility 以后只使用当日及历史数据。当前集合由现存 ETF 构成，明确保留 survivorship bias 限制。

## 动态 Coverage Gate

每个 ETF 的期望交易日从自身 `first_available_date` 到 `last_available_date` 计算，而不是强迫晚上市 ETF 覆盖 2018 年以前不存在的日期。上市后的内部缺口仍严格报告并使该 symbol 失败。全局检查 duplicate、null、正价格、OHLC 关系、volume/amount 非负和 schema。

## 可复现性

Raw snapshot 按 provider/interface/symbol/request/content 寻址；processed content hash 由 canonical panel、schema、normalizer、universe、anchors 和 raw snapshot IDs 共同决定。离线模式禁止 provider 调用，只允许 RAW_SNAPSHOT 重建。

## 策略门禁

在研究 dataset 的 quality、manifest、lineage、hash、offline rebuild 全部通过前，不生成 momentum、ranking、signals、targets 或任何策略绩效。
