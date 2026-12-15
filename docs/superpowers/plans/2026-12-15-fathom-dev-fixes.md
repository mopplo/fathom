---
name: "Fathom dev fixes"
overview: "Fixes on the dev branch (84b0376), in priority order: first the six critical execution-layer issues (daily loss stop counting buys as losses, mode=off not stopping paper, no chat check on Telegram commands, live orders not committed atomically, wrong live fee units and missing precision handling, inverted live gate condition) plus reduce-only halt; then the scan-side issues inherited from main (snapshot foreign keys, transactions and LLM spend tracking, Telegram escaping, trades settlement, dedupe)."
todos:
  - id: "t0-baseline"
    content: "安装 uv 并跑出基线；线上查看 exec_controls 和 job_runs；如果 live 开着就先 /kill 并关闭 EXEC_LIVE_ENABLED"
    status: in_progress
  - id: "t1-fakes"
    content: "tests/exec_fakes.py：用内存实现的 FakeRepos 和 FakeConn，给执行引擎测试用"
    status: pending
  - id: "t2-mode-halt"
    content: "mode=off 不再被 force_mode 绕过；halt 和日亏损只拦买入；exec_job 在 halted 时仍然允许平仓"
    status: pending
  - id: "t3-realized-pnl"
    content: "exec_fills 增加 realized_pnl_usd；today_exec_pnl 和 live_gate 的兜底都改成按已实现盈亏计算"
    status: pending
  - id: "t4-live-gate"
    content: "live gate 要求已平仓笔数 >= 20，并更新测试"
    status: pending
  - id: "t5-atomic"
    content: "每笔订单在下单前后各 commit 一次；reconcile 发现过期的 live pending 就 halt；settle 异常时先 rollback"
    status: pending
  - id: "t6-binance"
    content: "Binance 手续费按币种解析、按扣费后数量记账、amount_to_precision、卖出数量不超过可用余额"
    status: pending
  - id: "t7-tg-allowlist"
    content: "Telegram webhook 按 TELEGRAM_ALLOWED_CHAT_IDS 白名单过滤，未配置时一律拒绝（文本命令和 callback 都查）"
    status: pending
  - id: "t8-infra"
    content: "集成测试 conftest、scan_fixes 迁移、CI 加 Postgres 服务"
    status: pending
  - id: "t9-prune"
    content: "prune_snapshots 只删除未被引用的旧快照"
    status: pending
  - id: "t10-scan-tx"
    content: "scan 每个市场一个独立事务、LLM 用量走 autocommit 连接、推送失败不回滚、可注入依赖"
    status: pending
  - id: "t11-tg-escape"
    content: "Telegram 推送文本做 HTML 转义"
    status: pending
  - id: "t12-trades-settle"
    content: "trade_pnl 纯函数、settle 结算 trades、journal 显示 PnL"
    status: pending
  - id: "t13-dedupe"
    content: "FORECAST_COOLDOWN_HOURS 冷却、has_recent_forecast、calibration 显示去重后的均值"
    status: pending
  - id: "t14-verify"
    content: "跑全部检查、推送迁移、重置被误熔断的策略、部署 Worker 白名单、手动触发 workflow、更新 README"
    status: pending
isProject: false
---

# Fathom dev 分支修复实施计划

> 基线：`dev` 分支 `84b0376`。执行方式：按 superpowers:subagent-driven-development 或 executing-plans 逐个任务执行，每个任务都走 TDD 流程（先写失败的测试、确认失败、实现、确认通过、提交）。计划确认后，同时存一份到 `docs/superpowers/plans/2026-12-15-fathom-dev-fixes.md`。

**目标：** 让执行层的账本、熔断和 live 下单真正可靠；修好扫描侧从 v0 带过来的问题。

**范围外（这次不做）：** 用未收盘 K 线做信号、GitHub Actions 和 Fly 同时跑 paper、`pred_edge` 报价过期、anon 读权限、reconcile 不带交易对调用 `fetch_open_orders`。

**全局约束**
- Python 3.12、psycopg3、不引入 ORM、不新增依赖（ccxt 仍然放在 `live` extra 里）。
- 表结构变更全部放新迁移文件，不修改已有迁移。
- halt 采用只减仓（reduce-only）语义：只拦买入；策略自己发出的平仓卖出照常执行。

## 修复后的执行流程

```mermaid
flowchart TD
    signal[策略信号] --> offCheck{"controls.mode == off?"}
    offCheck -->|是| skipped[skipped]
    offCheck -->|否| gate[RiskGate]
    gate -->|"halted 或日亏损: 只拦 buy"| rejected[rejected]
    gate -->|allow| pending["写入 pending 订单并 commit"]
    pending --> venue["Paper 或 Binance 下单"]
    venue --> ledger["fill + realized_pnl + position, commit"]
    reconcileNode["reconcile: 存在过期的 live pending"] --> halt[halt 策略]
```

---

## 第一部分：执行层

### 任务 0：基线和线上排查

- 本机安装 `uv`（`powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`），然后执行 `uv sync --extra dev --extra live`、`uv run pytest -q`、`cd web; npm install; npm run typecheck; npm test`，记录基线。
- 线上排查，在 Supabase 上执行：
  - `select strategy,mode,halted,halt_reason from exec_controls;`
  - `select job_name,status,error,started_at from job_runs order by started_at desc limit 30;`
- 如果 Fly 上开着 `--live`：先发 `/kill`，并执行 `fly secrets set EXEC_LIVE_ENABLED=0`，等全部修完再恢复。

### 任务 1：执行引擎测试替身

**文件：** 新建 [tests/exec_fakes.py](tests/exec_fakes.py)

用内存实现 `FakeRepos`，覆盖 `fathom.exec.engine` 用到的所有 repos 函数：`get_exec_controls`、`upsert_exec_controls`、`list_exec_positions`、`get_exec_position`、`upsert_exec_position`、`find_exec_order_by_client_id`、`insert_exec_order`、`update_exec_order_status`、`insert_exec_fill`、`today_exec_pnl`、`last_order_age_seconds`、`halt_exec_strategy`、`upsert_paper_position`、`insert_paper_fill`、`get_paper_position`、`list_open_pred_exec_markets`。

测试里用 `monkeypatch.setattr("fathom.exec.engine.repos", fake)` 注入。再配一个 `FakeConn`，只记录 `commit()` 的调用次数。

```python
class FakeConn:
    def __init__(self): self.commits = 0
    def commit(self): self.commits += 1
    def rollback(self): pass
```

后面的任务 2 到 5 都会用到这个替身。

### 任务 2：mode=off 必须生效，halt 改为只减仓

**文件**
- [src/fathom/exec/engine.py](src/fathom/exec/engine.py)：`process_signal`
- [src/fathom/exec/risk_gate.py](src/fathom/exec/risk_gate.py)
- [src/fathom/jobs/exec_job.py](src/fathom/jobs/exec_job.py)：live 分支里处理 halted 的那段
- 测试：[tests/test_risk_gate.py](tests/test_risk_gate.py)、新建 [tests/test_exec_engine.py](tests/test_exec_engine.py)

**engine：** 先检查数据库里的 mode，`force_mode` 不能覆盖 off：

```python
controls = self._ensure_controls(signal.strategy, signal.lane)
if controls.mode == "off":
    return {"status": "skipped", "reason": "mode_off"}
mode: Mode = force_mode or controls.mode
```

**risk_gate：** halted 和日亏损只拦买入：

```python
if controls.halted and intent.side == "buy":
    return GateReject(reason=f"halted:{controls.halt_reason or 'manual'}")
...
if intent.side == "buy" and today_pnl <= -abs(controls.daily_loss_limit_usd):
    return GateReject(reason="daily_loss_limit")
```

**exec_job：** halted 时先 `cancel_all()`，但不要 `continue`，继续执行 `run_strategy`（买入会被 gate 拦下，卖出放行），并在 detail 里记 `halted_reduce_only=True`。

**测试**
- risk gate 增加三个用例：halted 加 sell 应该放行；halted 加 buy 应该拒绝（保留原用例）；`today_pnl=-5` 加 sell 应该放行。
- engine 测试：controls 设为 `mode="off"`，以 `force_mode="paper"` 调用 `process_signal`，预期返回 `skipped`，并且 FakeRepos 里没有任何订单。

### 任务 3：每日盈亏改成按已实现盈亏计算（严重问题 1）

**文件**
- 新建 [supabase/migrations/20261216000000_exec_fixes.sql](supabase/migrations/20261216000000_exec_fixes.sql)：

```sql
ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS realized_pnl_usd DOUBLE PRECISION;
CREATE INDEX IF NOT EXISTS idx_exec_orders_live_pending
  ON exec_orders (strategy, mode, status, created_at);
```

- [src/fathom/exec/engine.py](src/fathom/exec/engine.py)
  - `_apply_fill_to_position` 改为返回这笔成交带来的已实现盈亏：买入为 `-fee_usd`（同时把它计入持仓的 realized），卖出为 `(price - avg) * qty - fee_usd`。
  - 调整顺序：先调用 `_apply_fill_to_position` 得到 `realized`，再调用 `insert_exec_fill(..., realized_pnl_usd=realized)`。
- [src/fathom/db/repos.py](src/fathom/db/repos.py)
  - `insert_exec_fill` 增加 `realized_pnl_usd` 参数。
  - `today_exec_pnl` 改为：

```sql
SELECT COALESCE(SUM(COALESCE(f.realized_pnl_usd, 0)), 0) AS pnl
FROM exec_fills f JOIN exec_orders o ON o.id = f.order_id
WHERE o.strategy = %s AND o.mode = %s
  AND f.created_at >= date_trunc('day', NOW() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
```

- [src/fathom/exec/live_gate.py](src/fathom/exec/live_gate.py)：兜底的盈亏计算从"现金流"改为 `SUM(COALESCE(f.realized_pnl_usd,0))`。

**测试（engine 加 FakeRepos）**
- 买入 $50（手续费 0.05）之后，`today_exec_pnl` 应该等于 -0.05，而不是 -50。
- 同一天随后发出的 sell 信号应该被放行，策略不被 halt。
- 价格从 100 涨到 110 后卖出，记录的 `realized_pnl_usd` 约等于 `10*qty - fee`。

### 任务 4：live gate 必须要求足够的已平仓笔数（严重问题 6）

**文件：** [src/fathom/exec/live_gate.py](src/fathom/exec/live_gate.py)；测试 [tests/test_live_gate.py](tests/test_live_gate.py)

```python
if closed < min_closed:
    return LiveGateResult(False, f"insufficient_closed_trades:{closed}<{min_closed}")
```

新增用例：`n_fills=25`、`closed=3`，预期拒绝，原因以 `insufficient_closed_trades` 开头。现有用例里对 `insufficient_paper_trades` 的断言同步改成新的原因字符串。

### 任务 5：live 下单和数据库提交保持一致（严重问题 4）

**文件**
- [src/fathom/exec/engine.py](src/fathom/exec/engine.py)：`process_signal`
  - 写入 `pending` 订单后立即 `self.conn.commit()`，然后才调用交易所下单。
  - 写完 fill 和 position 之后再 `self.conn.commit()`。
  - 被拒订单写入后也 commit。

  这样每笔订单都是独立的持久化单元，后面某个策略出错导致回滚，不会抹掉一笔真实成交。
- [src/fathom/exec/reconcile.py](src/fathom/exec/reconcile.py)：开头新增一项检查。如果存在超过 120 秒、mode 为 live、状态仍是 `pending` 的订单（说明已经发往交易所，但结果没有落库），就 halt，原因记为 `stale_pending_live_order`，需要人工核对。

```python
stale = conn.execute(
    "SELECT COUNT(*)::int AS n FROM exec_orders WHERE strategy=%s AND mode='live' "
    "AND status='pending' AND created_at < NOW() - INTERVAL '120 seconds'",
    (strategy,),
).fetchone()
```

- [src/fathom/jobs/settle.py](src/fathom/jobs/settle.py)：外层 `except` 改为先 `conn.rollback()`，再 `finish_job_run`，写法和 `exec_job` 一致。

**测试**
- engine 测试：用一个 `place()` 会抛异常的假 adapter，断言抛异常之前 `FakeConn.commits >= 1`，并且订单停留在 `pending`。
- reconcile 测试：用假 conn 返回 `n=1`，断言调用了 halt，并且 `ok=False`。

### 任务 6：Binance 手续费币种和下单精度（严重问题 5）

**文件：** [src/fathom/exec/adapters/binance_live.py](src/fathom/exec/adapters/binance_live.py)；测试 [tests/test_binance_live.py](tests/test_binance_live.py)

- `_ex()` 创建交易所实例后调用 `ex.load_markets()`。
- `place()`
  - 卖出时先查可用余额：`free = ex.fetch_balance()["free"][base]`，`qty = min(intent.qty, free)`。
  - 买卖都用 `float(ex.amount_to_precision(market, qty))` 取整；取整后为 0 的直接拒绝，原因为 `qty_below_precision`。
- 新增纯函数解析手续费，优先读 `order["fees"]` 列表，没有再读 `order["fee"]`：

```python
def _net_fill(filled: float, price: float, fees: list[dict], base: str, quote: str) -> tuple[float, float]:
    """Return (net_base_qty, fee_usd)."""
    net, fee_usd = filled, 0.0
    for f in fees:
        cost = float(f.get("cost") or 0)
        cur = str(f.get("currency") or "").upper()
        if cur == base:
            net -= cost
            fee_usd += cost * price
        elif cur == quote:
            fee_usd += cost
    return net, fee_usd
```

  返回的 `OrderResult.qty` 用扣除手续费后的 `net`，`fee_usd` 用换算成美元的值。BNB 抵扣等其他币种的手续费按 0 处理，原始数据保留在 `raw` 里。

**测试**
- `_FakeEx` 增加 `load_markets`、`amount_to_precision`（按 6 位小数截断）以及 `fetch_balance` 返回的 `free` 字段。
- 买入时手续费是 `{"cost":0.00001,"currency":"BTC"}`，预期 qty 为 `filled - 0.00001`，`fee_usd` 为 `0.00001*price`。
- 卖出时 `intent.qty` 大于可用余额，预期下单数量等于可用余额。
- 数量低于精度时，预期拒绝。

### 任务 7：Telegram 命令加 chat 白名单（严重问题 3）

**文件**
- [web/src/telegram.ts](web/src/telegram.ts)
- [web/src/env.ts](web/src/env.ts)：增加 `TELEGRAM_ALLOWED_CHAT_IDS?: string`
- [web/src/index.tsx](web/src/index.tsx)：webhook 处理
- 测试：[web/src/telegram.test.ts](web/src/telegram.test.ts)

```ts
export function isAllowedChat(chatId: number | undefined, allowedCsv: string | undefined): boolean {
  if (chatId === undefined || !allowedCsv) return false;
  return allowedCsv.split(",").map((s) => s.trim()).filter(Boolean).includes(String(chatId));
}
```

Webhook 在处理文本命令之前，先用 `update.message.chat.id` 检查白名单；处理 callback 之前，先用 `cb.message?.chat.id` 检查。不在白名单里的直接返回 `{ok:true}`，不做任何操作。没有配置白名单时一律拒绝，也就是默认关闭。

测试覆盖：未配置、在白名单内、不在白名单内、白名单里带空格。README 的 secrets 列表补上 `TELEGRAM_ALLOWED_CHAT_IDS`。

---

## 第二部分：扫描侧（从 main 带过来的问题，dev 上仍然存在）

### 任务 8：集成测试基础设施

**文件**
- 新建 [tests/integration/conftest.py](tests/integration/conftest.py)
  - 只读取 `FATHOM_TEST_DATABASE_URL`，没有设置就跳过；
  - 每个测试前执行 `TRUNCATE ... RESTART IDENTITY CASCADE`，表的范围是所有迁移创建的表，包括 `exec_*` 和 `chain_*`。
- 修改 [.github/workflows/ci.yml](.github/workflows/ci.yml)：python job 增加 `services: postgres:16`，用 `psql` 按顺序执行 `supabase/migrations/*.sql`，并设置 `FATHOM_TEST_DATABASE_URL`。
- 新建 [supabase/migrations/20261216010000_scan_fixes.sql](supabase/migrations/20261216010000_scan_fixes.sql)：

```sql
CREATE INDEX IF NOT EXISTS idx_candidates_snapshot ON candidates (snapshot_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_snapshot ON forecasts (snapshot_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_market_created ON forecasts (venue, market_id, created_at DESC);
ALTER TABLE trades ADD COLUMN IF NOT EXISTS pnl_usd DOUBLE PRECISION;
ALTER TABLE trades ADD COLUMN IF NOT EXISTS settled_at TIMESTAMPTZ;
UPDATE job_runs SET status='error', error='stale: never finished', finished_at=NOW()
WHERE status='running' AND started_at < NOW() - INTERVAL '1 day';
```

### 任务 9：快照清理只删除未被引用的

**文件：** [src/fathom/db/repos.py](src/fathom/db/repos.py) 里的 `prune_snapshots`；测试 [tests/integration/test_repos.py](tests/integration/test_repos.py)

在 DELETE 语句里加两个条件：`NOT EXISTS (SELECT 1 FROM candidates c WHERE c.snapshot_id = s.id)` 和 `NOT EXISTS (SELECT 1 FROM forecasts f WHERE f.snapshot_id = s.id)`。

测试：一条 10 天前且被引用的快照，加一条 10 天前未被引用的快照，预期返回 1，被引用的那条保留。

### 任务 10：scan 事务隔离和 LLM 记账

**文件**
- [src/fathom/db/connection.py](src/fathom/db/connection.py)：`connect()` 和 `connection()` 都增加 `autocommit: bool = False` 参数。
- [src/fathom/jobs/scan.py](src/fathom/jobs/scan.py)
  - `run(*, adapter=None, research=None, notifier=None)`，方便测试注入。
  - `BudgetBreaker` 使用单独的 autocommit 连接，LLM 花费不随主事务回滚。
  - 每个市场的处理包进 `with conn.transaction():`，成为独立事务。
  - Telegram 推送单独用 try/except 包住，失败时增加 `notify_errors` 计数，不回滚 forecast。
  - 外层 `except` 先 `conn.rollback()`。
- 测试 [tests/integration/test_scan_job.py](tests/integration/test_scan_job.py)：用 fixture 数据构造 `PolymarketAdapter`，配 `FakeResearch`（cost 0.01）和一个总是抛异常的 `FakeNotifier`。断言：
  - `job_runs.status='ok'`；
  - forecasts 条数大于 0；
  - `llm_usage.cost_usd > 0`；
  - `notify_errors > 0`。

  另写一个用例：research 在某个市场上抛异常，其他市场照常写入。

### 任务 11：Telegram 推送转义

**文件：** [src/fathom/notify/telegram.py](src/fathom/notify/telegram.py)；测试 [tests/test_telegram.py](tests/test_telegram.py)

使用 `html.escape`，对 question 转义，对 rationale 先截断到 500 字符再转义。用 `httpx.MockTransport` 截获请求体，断言 `A &lt; B &amp; C` 和 `p&lt;50%` 都在其中。

### 任务 12：settle 结算 trades

**文件**
- [src/fathom/settle/metrics.py](src/fathom/settle/metrics.py)：新增 `trade_pnl(side, price, qty, fee_usd, outcome)`。买中的一方每份赔付 1，没买中赔付 0；结果减去 `price*qty` 和 `fee_usd`。
- [src/fathom/db/repos.py](src/fathom/db/repos.py)：新增 `list_unsettled_trade_markets(conn)` 和 `settle_trades(conn, venue, market_id, outcome) -> int`，后者写入 `settled=TRUE, pnl_usd, settled_at=NOW()`。
- [src/fathom/jobs/settle.py](src/fathom/jobs/settle.py)：处理完 forecasts 之后，遍历未结算的 trade 市场，只结算 outcome 为 yes 或 no 的；`detail` 增加 `trades_settled`。`run(*, adapter=None)` 改为可注入。
- [web/src/index.tsx](web/src/index.tsx) 的 `/api/journal` 返回 trades 的 `settled` 和 `pnl_usd`；[web/app](web/app) 的 journal 视图增加这两列。
- 测试
  - 单元测试：yes 方向赢（price 0.4、qty 10、fee 0.1，预期 5.9）、yes 方向输（预期 -4.1）、no 方向赢。
  - 集成测试：一笔未结算的 trade，用 fixture 里的 `cond-resolved` 跑 settle，断言已结算，并且 `get_open_exposure_usd` 为 0。

### 任务 13：forecast 去重冷却

**文件**
- [src/fathom/core/config.py](src/fathom/core/config.py)：新增 `forecast_cooldown_hours: float = Field(default=24.0, alias="FORECAST_COOLDOWN_HOURS")`
- [src/fathom/db/repos.py](src/fathom/db/repos.py)：新增 `has_recent_forecast(conn, venue, market_id, hours) -> bool`，条件是 `created_at > NOW() - make_interval(secs => hours*3600)`。
- [src/fathom/jobs/scan.py](src/fathom/jobs/scan.py)：candidate 照常写入；在 triage 之前检查冷却，命中就增加 `skipped_recent` 计数并跳过。
- [web/src/index.tsx](web/src/index.tsx) 的 `/api/calibration`：额外返回一组"每个市场只取最早一条 outcome"的去重均值和对应的 n；前端的 calibration 视图同时显示两组。
- [.github/workflows/scan.yml](.github/workflows/scan.yml)：增加 `FORECAST_COOLDOWN_HOURS: ${{ vars.FORECAST_COOLDOWN_HOURS || '24' }}`
- 测试：集成测试里连续跑两次 scan，第二次 forecasts 总数不变，`skipped_recent > 0`。

---

### 任务 14：验证和上线

- `uv run ruff check src tests`；`FATHOM_TEST_DATABASE_URL=... uv run pytest -q`；`cd web; npm run typecheck; npm test; npm run build`，全部通过。
- 在 Supabase 上按顺序执行 `20261216000000_exec_fixes.sql` 和 `20261216010000_scan_fixes.sql`。
- 对之前因为错误的日亏损口径被 halt 的策略，人工核对后执行 resume：`UPDATE exec_controls SET halted=false, halt_reason='' WHERE halt_reason='daily_loss_limit';`
- Worker：设置 `TELEGRAM_ALLOWED_CHAT_IDS`，然后 `npm run deploy`；用非白名单账号发 `/status`，确认没有任何回应。
- 手动触发 `scan.yml`、`exec_paper.yml`、`settle.yml`，检查 `job_runs` 全部是 ok，并抽查 `exec_fills.realized_pnl_usd` 有值。
- 更新 README：`TELEGRAM_ALLOWED_CHAT_IDS`、`FORECAST_COOLDOWN_HOURS`、只减仓的 halt 语义、集成测试的运行方式。
- live 只在 testnet 上重新验证，不在这次切换到真钱。
