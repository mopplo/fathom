# Fathom 策略框架与终端 UI：已实现内容总结

本文汇总 `dev` 分支上已经完成的工作，截至 2026-12-16（提交 `e30500d`）。按阶段拆分的实现记录在 [docs/superpowers/plans/](superpowers/plans/) 下的 `2026-12-16-*.md`。

## 1. 整体架构

线上运行和回测共用同一套策略、仓位、风控、成交和记账代码。两者只在数据来源（实时接口还是历史回放）和成交去向（交易所还是模拟器）上不同。

```mermaid
flowchart TD
    live["LiveMarketData 实时接口"] --> view["MarketDataView 只给已收盘 K 线"]
    replay["ReplayMarketData 历史回放"] --> view
    history["kline_history / quote_history"] --> replay
    view --> strategy["Strategy.on_tick 输出 View"]
    strategy --> sizer["Sizer 计算目标仓位"]
    sizer --> risk["PortfolioRisk 风控"]
    risk --> om["OrderManager 按差额下单"]
    om --> sim["FillSimulator 按盘口模拟成交"]
    om --> venue["Binance 实盘适配器"]
    sim --> fills["exec_fills 只追加"]
    venue --> fills
    fills --> pos["derive_positions 由成交推算持仓"]
    pos --> equity["equity_snapshots 权益快照"]
    equity --> risk
    fills --> gate["回测报告与实盘放行"]
```

## 2. 各层说明

### 2.1 策略接口（`src/fathom/strategy/`）

| 模块 | 作用 |
|--|--|
| `clock.py` | `SystemClock` 和 `FixedClock`，策略从这里取当前时间，测试和回测可以固定时间 |
| `marketdata.py` | `MarketDataView` 协议；`LiveMarketData` 包装 Binance 和 Polymarket 适配器；`closes()` 会丢掉还没收盘的 K 线 |
| `replay.py` | `ReplayMarketData`，只返回 `now` 之前的报价和 K 线，防止回测偷看未来 |
| `context.py` | `StrategyContext(now, data, positions, features)`，只读 |
| `view.py` | `View(instrument, kind, value, confidence, event_key, meta)`，`kind` 为 `probability`、`target_weight` 或 `alert` |
| `base.py` | `Strategy` 协议：`name`、`version`、`lane`、`cadence`、`on_tick(ctx)` |
| `registry.py` | 读取 `config/strategies.toml`，参数哈希作为版本号，判断是否满足放行条件 |

策略只负责输出观点，不建适配器、不写 SQL、不算仓位。

### 2.2 仓位与风控（`src/fathom/portfolio/`）

- **`sizer.py`**
  - 概率类观点：edge 先扣掉半个价差和手续费，再按打折 Kelly 算仓位。打折系数取 `KELLY_FRACTION` 配置，默认 0.25。
  - 权重类观点：按波动率目标缩放。
  - scan 推送的建议仓位和实际下单用的是同一个 Sizer，两边数字一致。
- **`risk.py`**：合并了原来的两套风控。保留只减仓（halt 时）、日亏损上限、下单冷却、白名单、报价过期检查，新增按 `event_key` 汇总的事件敞口上限（`bankroll × max_unresolved_exposure_pct`）。`fathom.exec.risk_gate` 仍可导入，内部转发到这里。

### 2.3 下单与成交（`src/fathom/exec/`）

- **`order_manager.py`**：比较目标仓位和当前持仓，按差额生成订单。订单状态是 `pending → submitted → partial / filled / rejected`，每次状态变化单独提交，进程中途退出也能看到订单停在哪一步。
- **`fill_sim.py`**：有盘口时逐档吃单，算出加权成交价，深度不够就部分成交；没有盘口时退回固定滑点，并标记 `fill_model=fixed`。下单时的报价快照写进 `exec_orders.quote_snapshot`。
- **`engine.py`**：精简为串联各层的协调器，可以注入 `store`（默认是 `fathom.db.repos`），测试用内存实现，不再整段 monkeypatch。
- 原来同步写 `paper_*` 表的逻辑已删除。

### 2.4 账本与权益（`src/fathom/ledger/`）

- **`positions.py`**：`derive_positions(fills)` 按加权平均成本从成交推算持仓。`exec_positions` 现在只是缓存，`fathom-rebuild-positions` 可以校验和重建。
- **`equity.py`、`mark.py`**：每次执行结束后按市价估值持仓，写入 `equity_snapshots`。日亏损熔断看“今日已实现 + 浮动盈亏”，不再只看已实现部分。估值失败不会让执行任务失败。
- **手动成交**：看板 `/fills` 在写 `trades` 的同时写入 `exec_fills`（`source='manual'`）。

### 2.5 回测（`src/fathom/backtest/`）

- **`runner.py`**：`run_backtest` 按固定步长推进时钟，复用上面的 Sizer、风控、成交模拟和持仓推算。
- **`report.py`**：扣成本后的盈亏、Sharpe、最大回撤、胜率、换手率；预测市场传入结算结果时，额外计算 Brier 分数和 log loss。
- **`cli.py`**：`fathom-backtest` 从 `kline_history` 读数据，结果写入 `backtest_runs`。支持 `cex_ma` 和 `crypto_tsmom_daily`；默认回测 `PAPER_SYMBOLS` 全部币种、用策略自己的 K 线周期，每个币一份 sleeve，与执行器一致。
- 验收用例：`cex_ma` 的回测结果和逐笔手算一致。

### 2.6 行情采集（`src/fathom/history/`）

`fathom-history` 写入回测和回放用的历史表：

- **`kline_history`**：`PAPER_SYMBOLS` 里的每个交易对，1h 和 1d 两种周期，只写已收盘的 K 线。普通运行拉最近 1000 根，`--backfill-days N` 从 N 天前往后翻页补齐。
- **`quote_history`**：最近 24 小时出现过、还没到期的 PRED 候选市场，每分钟一条，买卖各存 10 档，格式和成交模拟器读取的一致。
- 重复写入会被忽略。K 线和盘口分开提交，一边失败不影响另一边。

### 2.7 调度与并发（`src/fathom/runner/`）

- **`scheduler.py`**：`fathom-exec --loop` 按每个策略的 `cadence_seconds` 判断是否到期，只跑到期的策略。
- **`locks.py`**：每个策略运行前取 Postgres advisory lock。被别的进程占用就跳过，并在 `job_runs.detail` 记 `skipped: locked`；锁函数本身出错时照常运行，避免因为锁故障停掉交易。
- **`store.py`**：`ExecStore` 协议，执行层用到的数据库函数都在里面。

### 2.8 实盘放行（`src/fathom/exec/live_gate.py`）

同时满足以下条件才走实盘，否则退回 paper：

1. 环境变量 `EXEC_LIVE_ENABLED=1`；
2. 数据库里该策略的 `mode` 是 `live`；
3. `backtest_runs` 里最新的评估报告满足 `strategies.toml` 的 `promotion` 条件（样本数、扣成本后的 edge、最大回撤）。

没有报告时，原因记为 `no_evaluation_report`。

## 3. 策略一览

配置在 `config/strategies.toml`。版本号是参数的哈希，改参数就会生成新版本，订单和 forecast 都会记下版本号。

| 策略 | 市场 | 运行周期 | 做什么 | 默认是否运行 |
|--|--|--|--|--|
| `cex_ma` | CRYPTO | 1 小时 | BTC/ETH 1 小时均线 20/50 金叉死叉，只用已收盘 K 线。保留作为基础设施测试策略 | 是 |
| `pred_edge` | PRED | 1 小时 | 读取最新 LLM forecast，只输出概率观点，由 Sizer 决定仓位 | 是 |
| `polymarket_prob` | PRED | 1 小时 | scan 的 LLM 概率估计（prompt v1） | 随 scan 运行 |
| `crypto_tsmom_daily` | CRYPTO | 1 天 | 日线时间序列动量，20 日回看，波动率目标 2%，只做多 | 否 |
| `pred_struct_arb` | PRED | 5 分钟 | 同一 negRisk 事件下 YES 卖价之和小于 1 减成本时买入整组 | 否 |
| `crypto_funding_carry` | CRYPTO | 8 小时 | 资金费率高于阈值时记录“现货多 + 永续空”观点，不下单 | 否 |

三条新策略只在显式指定时运行，例如：

```bash
fathom-exec --mode paper --strategies crypto_tsmom_daily
```

各策略的放行条件：

| 策略 | 最少样本 | 扣成本后最低 edge | 最大回撤 |
|--|--|--|--|
| `cex_ma` | 20 | 0 | 25% |
| `pred_edge` | 100 | 0.02 | 10% |
| `polymarket_prob` | 100 | 0.02 | 10% |
| `crypto_tsmom_daily` | 20 | 0 | 25% |
| `pred_struct_arb` | 50 | 0.02 | 10% |
| `crypto_funding_carry` | 30 | 0 | 15% |

## 4. 前端看板（`web/`）

视觉方向是机构级深色交易终端，规范写在 [DESIGN.md](../DESIGN.md)。

- **视觉体系**：四层背景、发丝线和强调线两级分隔、色盲也能区分的涨跌色、IBM Plex 字体、数字等宽对齐。不用渐变、发光和卡片堆叠。
- **样式拆分**：`web/app/styles/tokens.css`、`layout.css`、`components.css`。
- **组件拆分**：`layout/Shell.tsx`（顶栏、状态栏），`views/PredView.tsx`、`CryptoView.tsx`、`ChainView.tsx`、`StrategiesView.tsx`。
- **交互细节**：
  - PRED 表头可按 M、EDGE、TTL 排序，表头固定；
  - 盘口显示累计深度；
  - 命令面板分组并标出快捷键；
  - 状态栏显示距上次成功刷新的毫秒数；
  - 价格闪烁改得更克制。
- **STRATEGIES 页签**（快捷键 `4`）：每个策略的模式、版本、回测盈亏、离放行还差多少样本、回撤对比上限；带回撤阴影的权益曲线；回测列表；订单流水，点开可以看下单时的报价快照。
- **新接口**（`web/src/index.tsx`）：`/api/strategies`、`/api/equity?strategy=`、`/api/orders`、`/api/backtests`。缺表时返回空列表和错误信息，不返回 500。

## 5. 命令行

| 命令 | 作用 |
|--|--|
| `fathom-exec --mode paper --strategies cex_ma,pred_edge [--loop]` | 执行策略；`--loop` 按运行周期调度 |
| `fathom-history [--backfill-days N]` | 采集 K 线和 Polymarket 盘口 |
| `fathom-backtest --strategy cex_ma --from ... --to ... [--symbol BTCUSDT,ETHUSDT] [--interval 1h]` | 回测并写入 `backtest_runs` |
| `fathom-rebuild-positions` | 从成交重建持仓缓存 |
| `fathom-scan`、`fathom-settle`、`fathom-chain-scan` | 原有任务，未改名 |

## 6. 数据库迁移

本轮新增 4 个迁移文件，已在 Supabase 执行：

| 文件 | 内容 |
|--|--|
| `20261217000000_order_state.sql` | `exec_orders` 增加 `quote_snapshot`、`fill_model`、`submitted_at`、`filled_qty`，状态允许 `partial` |
| `20261218000000_ledger.sql` | `exec_fills` 增加 `source` 等字段、`order_id` 可空；新建 `equity_snapshots` |
| `20261219000000_history.sql` | 新建 `quote_history`、`kline_history`、`backtest_runs` |
| `20261220000000_strategy_versions.sql` | `exec_orders` 增加 `strategy_version` |

代码在迁移执行前也能安全运行：缺列时不写该列，缺表时降级处理。

## 7. 定时任务（GitHub Actions）

| Workflow | 频率 | 内容 |
|--|--|--|
| `scan.yml` | 每 2 小时 | 扫描 Polymarket、LLM 估概率、推送 |
| `exec_paper.yml` | 每 15 分钟 | `cex_ma` 和 `pred_edge` paper 执行 |
| `cex_paper.yml` | 每小时 | 旧版 CEX paper |
| `settle.yml` | 每天 | 结算 forecast |
| `history.yml` | 每 15 分钟 | 采集 K 线和盘口；手动触发时可填 `backfill_days` |
| `ci.yml` | 推送到 `main` / `dev`，以及 pull request | 在临时 Postgres 上跑全部迁移，再跑 ruff 和 pytest；web 做类型检查和测试 |

GitHub 只从默认分支 `main` 运行定时任务，`dev` 合并进 `main` 后以上改动才会生效。

## 8. 待办与已知限制

**上线步骤**

- 把 `dev` 合并进 `main`。
- 手动触发一次 `history`，`backfill_days` 填 `730`，补两年日线。
- 在 `web` 目录执行 `npm run deploy`，发布新看板。
- Fly 常驻进程需要更新时，在另一台电脑执行 `fly deploy --ha=false`。

**已知限制**

- 盘口历史无法回补，PRED 和结构套利的回放要等积累几天数据。
- 所有策略都还没有回测报告，实盘放行会返回 `no_evaluation_report`。这是预期行为。
- `crypto_funding_carry` 没有接资金费率数据源，现在不会产生观点。
- `pred_struct_arb` 每条腿固定 10 美元，没有检查各腿盘口深度；事件敞口只计入本腿市场。
- `crypto_tsmom_daily` 只做多，单一回看周期。
- `pred_edge` 依赖 LLM 概率，还没有按校准结果往市场价收缩。
- 实盘只支持 CRYPTO 现货，PRED 和 CHAIN 没有实盘下单。
