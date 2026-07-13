# Phase 2A 账户级回测引擎设计

## 边界

保留现有 `run_factor_backtest`、forward-return portfolio 和 factor weights。新增账户引擎只读取 Phase 1B processed panel，不修改数据、provider、validator、复权或单位语义。

## 数据流

```text
Signal(t close known)
-> Order(created at t, quantity sized with t raw_close)
-> Broker(t+1 raw_open only)
-> Fill(cost and slippage included)
-> Position + Cash
-> Portfolio mark-to-market(t raw_close)
-> daily NAV + benchmark + metrics
```

`Signal` 不改变账户。订单在信号日创建并排队，严格在下一交易日执行。引擎不会向信号处理代码暴露 t+1 close 或 adjusted execution price。

## 模块职责

- `signal.py`：Signal 与 BUY/SELL/HOLD action。
- `order.py`：Order、side、status。
- `fill.py`：不可变成交记录。
- `position.py`：shares、avg_cost、market_value。
- `cash.py`：现金扣款/入账并拒绝透支。
- `costs.py`：既保留因子换手成本函数，也新增账户 CostModel。
- `broker.py`：使用 raw open 执行并校验现金/持仓。
- `portfolio.py`：保留因子收益函数，并新增账户 Portfolio。
- `engine.py`：保留因子引擎，并新增账户每日循环。
- `benchmark.py`：以 benchmark adjusted close 归一化为 NAV。
- `metrics.py`：账户绩效、回撤、Calmar、turnover、win rate。
- `config.py`：读取 JSON-compatible YAML 并验证参数。

## 关键口径

- 信号时间：t 日收盘后。
- 成交时间：t+1 交易日开盘。
- 成交基准价：`raw_open[t+1]`。
- 买入滑点：`raw_open * (1 + bps/10000)`。
- 卖出滑点：`raw_open * (1 - bps/10000)`。
- commission：成交金额乘 commission rate，直接进入 cash。
- 账户每日估值：`raw_close`；这与真实持股价格尺度一致。
- benchmark：`adj_close` 归一化，反映复权总收益路径。
- 第一阶段只允许 long-only、整数份额、无融资、无卖空。

## 拒绝与异常

- BUY 总支出超过 cash：订单 `REJECTED`，不生成 Fill。
- SELL 数量超过持仓：订单 `REJECTED`，不生成 Fill。
- 同日或无下一交易日的 signal：不成交；最后交易日 signal 明确拒绝。
- 缺少 raw open/raw close、重复 date-symbol、负成本参数：立即抛出明确异常。

## 验收

新增买入、卖出、手续费、滑点、未来函数、空仓、全仓、多日持仓测试；运行完整 unittest、compileall 和真实 Phase 1B buy-hold demo，生成 portfolio history、trades、benchmark、metrics 和 Markdown 报告。
