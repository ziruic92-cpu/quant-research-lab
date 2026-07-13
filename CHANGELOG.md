# Changelog

## v1.1.0-audited - 2026-07-13

首个正式冻结版本。

### Data

- 冻结 Tushare 主数据、TdxQuant 独立核验和 Phase 3A 长历史 ETF dataset。
- 保存 raw/processed/manifest/lineage/quality report 和离线重建语义。
- 对四个孤立复权记录建立在线证据和显式分类。

### Backtest

- 固定 `t` 日收盘信号、`t+1` raw open 成交、raw close 估值。
- 增加公司行为事件簿、现金分红应收、拆分/合并份额处理。
- 增加订单生命周期、费用分项、整手、lagged ADV、部分成交和原子结算。
- 增加独立 Decimal 账本、benchmark 和 metrics reconciliation。

### Audit

- 移除 `next_open_available` 对 eligibility 的未来信息泄漏。
- 增加 golden cases、fault injection、Holdout 日期扫描和凭据扫描。
- Phase 4A 工程门禁通过；策略结论保持 `BASELINE NOT SUPPORTED`。

### Release

- 将包版本更新为 `1.1.0`，引擎版本保持 `1.1.0-audited`。
- 增加 Git 数据/工件 allowlist、release manifest、一键测试、Demo 和断网复现入口。
- 在 clean Git index snapshot 中离线安装锁定依赖并通过 144 个测试；补充 `scipy` 直接依赖。
- 正式行情、运行输出、第三方论文和个人学习二进制不进入 Git。
