# Phase 4A 学习二：公司行为与 ETF 账户会计

## 为什么不能直接使用 adj_factor 改份额

`adj_factor` 变化既可能来自现金分红，也可能来自拆分、合并或折算。现金分红增加应收/现金，不增加份额；拆并才改变份额。把所有因子变化都当作份额事件会伪造持仓和 NAV。

## 冻结会计规则

- 23 次因子变化全部进入显式事件簿：18 次现金分红、5 次份额事件。
- record date 收盘后保存 entitlement quantity。
- ex date 开盘前确认 receivable，并计入 equity，但不能用于买入。
- pay date 开盘前把 receivable 转为 cash。
- 份额事件在官方 effective date 开盘前调整 position、average cost 和 remaining order。
- 原始订单数量不覆盖；事件 `(event_id, step)` 幂等。
- 账户恒等式：`equity = cash + receivables + shares * raw_close`。

## 独立证据

现金分红来自 Tushare `fund_div`；拆并比例来自交易所公告 PDF。原始响应、公告文件及 SHA256 位于 `artifacts/audit/phase4a/corporate_actions/`。

## 面试表达

公司行为不是“数据清洗细节”，而是账户会计事件。应区分数据供应商的复权语义、生产现金账户和审计再投资路径。
