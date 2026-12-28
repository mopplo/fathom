# Fathom 看板信息架构重排设计

日期：2026-12-24 · 状态：待评审

## 1. 背景与目标

现在的看板按系统内部结构组织：首页上方叠了四条仪表条（顶栏、管线心跳、执行条、底部状态栏），Overview 一屏 8 个板块，术语直接上屏，没有结论。同一个策略状态在执行条、组合表、放行闸门、STRATEGIES 页各出现一次。

接下来 2–4 周的主线是 **PRED：证明 AI 或定量模型在哪一类预测市场上扣成本后有优势**。看板最终要成为可以长期做研究的 AI 量化工具。

目标：

- 导航按"要干什么"分，不按市场分。
- 每个关键数字旁边配一句能直接读懂的英文结论。
- 现有功能一个不丢，只换位置。
- 保留 `DESIGN.md` 的深色终端视觉体系，不换皮。

## 2. 调研结论（决定设计的部分）

- 盈利的开源 Polymarket 项目都很窄，优势来自专门的数据或速度（BTC 5 分钟做市、GFS 集合预报给天气市场定价），不是通用 LLM。
- 公开数据里通用 LLM 预测没有跑赢 Polymarket（12 个模型、1568 个事件，最好 Brier 0.546 对市场 0.498）。有价值的问题是"哪一类市场、哪个定价来源有优势"。
- 评估建议：重点看 AI 和市场分歧大的案例；有效样本按独立事件计；按事件 bootstrap。
- Freqtrade、Hummingbot/Condor、Jesse、dbf-poly-agent 都按工作流分页；系统健康放状态栏或日志，不占首页。Metaculus 战绩页的核心是校准曲线和 Brier 对比。

## 3. 信息架构

```
┌ FATHOM.  Today │ Markets │ Evidence │ Ledger         ● all jobs ok   PAPER ┐
│                                                                            │
│                              页签内容                                       │
│                                                                            │
└ poly LIVE · binance LIVE · lag 820ms · error text                  ? keys ┘
```

- **顶栏**：品牌、四个页签、健康灯、执行模式（PAPER / LIVE / HALTED）。
- **健康灯**：取各任务心跳（scan / exec / settle / chain）里最差的状态。绿色写 `all jobs ok`，否则写最差那个，如 `settle late 3h`。点击打开运维抽屉。
- **运维抽屉**：各任务心跳和错误、今日漏斗（候选、预测、订单、成交、链上信号）、LLM 花费、执行控制（暂停、恢复、只减仓）。即现在的 `SystemPulse`、`ExecPanel`、LLM 抽屉合并。
- **底部状态栏**：只保留 WebSocket 状态、刷新延迟、错误信息、快捷键入口。候选数、预测数、LLM 花费移入运维抽屉。
- **删除**：`SystemPulse` 整条、执行条（exec strip）。

快捷键：`1` Today、`2` Markets、`3` Evidence、`4` Ledger、`o` 运维抽屉、`f` 记成交、`j`/`k` 在列表中移动、`/` 搜索、`?` 快捷键、`Cmd+K` 命令面板。原 `0` 和 `g c`、`g l` 删除（校准和 LLM 已有固定位置）。

## 4. 各页签

### 4.1 Today（首页）

回答：今天怎么样，要不要我动手。

自上而下：

1. **告警**（`ActionAlerts`）：只有存在告警时才显示。
2. **三句结论**，每句一行，左边标签右边结论：
   - `Edge` — PRED 优势结论，规则见第 5 节。
   - `Money` — `$125.40 equity · +$1.20 today · 2 open positions`
   - `System` — `All jobs on schedule` 或 `settle has not run for 26h`
3. **策略表**：每个策略一行，列为 strategy、stage、reason、samples（进度条 + `37/100`）、PnL。stage 规则见第 5 节。`Idle` 的策略默认折叠成一行 `3 idle strategies`，点击展开。行点击跳到 Evidence 对应段落。
4. **持仓**（紧凑版）：instrument、side、unreal、age，最多 5 行，更多跳 Ledger。
5. **最近成交**：最多 5 条，显示策略、标的、方向、成交价、下单理由（PRED 取 forecast rationale 首句）。重复拒单仍折叠。

### 4.2 Markets

回答：现在有什么机会。即现在的 PRED / CRYPTO / CHAIN 三个 lane，合成一页，顶部子页签切换。

- **PRED**：沿用 `PredView` 的表格和详情面板。表格列改为 market、category、mkt、AI（校准后）、net edge、source、TTL。`source` 为 `LLM` 或 `vol model`。详情面板保留盘口深度，加上 forecast 理由和反方观点。
- **CRYPTO**：沿用 `CryptoView`。
- **CHAIN**：沿用 `ChainView`（交易对列表和信号）。
- 子页签内的 ALL / EXEC 筛选保留，放在表格上方。

### 4.3 Evidence

回答：哪类市场、哪个模型真有优势。

1. **PRED 总结论**：同 Today 的 Edge 结论，加 skill 和 95% 置信区间、收缩权重。
2. **校准曲线**：横轴预测概率，纵轴实际发生率，十个分桶；两条线分别是 AI 和市场价，加对角线参考。点的大小表示样本数。
3. **Brier skill 随时间**：按结算周累计的 skill 曲线和置信带。
4. **按类别拆分**：表格，列为 category、n、AI Brier、mkt Brier、skill（CI）、verdict。按 n 降序。
5. **按定价来源拆分**：现有 A/B 对照组表（LLM sees price、LLM blind、vol model），保留盲测说明。
6. **分歧案例**：只取 AI 和市场价相差 ≥ 0.10 的已结算事件，给出 n、两边 Brier、skill（CI）。
7. **CRYPTO**：策略对比买入持有的表（来自现有 `AiEvidenceGrid`）和回测列表（来自 `StrategiesView`）。
8. **CHAIN**：前瞻收益表（来自现有 `AiEvidenceGrid`），保留 FDR 标记和说明。

### 4.4 Ledger

回答：钱和订单的完整记录。

- 总权益、已实现、未实现、今日（来自 `PortfolioStrip`）。
- 权益曲线，可切换策略（来自 `PortfolioStrip`，带回撤阴影）。
- 分策略账本表（来自 `PortfolioStrip`）。
- 全部持仓（来自 `RiskAndPromotion`）。
- 订单流水，点开看下单时的报价快照（来自 `StrategiesView`）。
- Journal（原抽屉）和"记成交"按钮。

## 5. 结论文案规则

所有结论为纯函数，放在 `web/app/lib/verdict.ts`，单独测试。

**PRED 优势结论**（输入 `ai_edge.pred`）：

| status | 文案 |
|--|--|
| `cold_start` | `Collecting — 37/100 settled, too early to judge` |
| `blocked_negative_skill` | `No edge — AI is 3.1% worse than the market. New orders paused.` |
| `blocked_uncertain` | `Not proven — AI is 1.2% better, but the 95% range still includes zero. New orders paused.` |
| `calibrated` | `Edge — AI is 2.4% better (95% range 0.6% to 4.1%). Trading at 40% weight.` |

百分比为 skill × 100。样本下限取 `pred_edge` 的 `promotion.min_samples`。

**策略阶段**（输入 `promotion` 行）：

| 条件（按顺序判断） | stage | reason 示例 |
|--|--|--|
| `stage == LIVE` | `Live` | `Live since gate cleared` |
| `stage == READY` | `Edge, waiting` | `Gate passed; switch to live by CLI` |
| `last_activity_at` 为空或早于 7 天前 | `Idle` | `No orders or forecasts in 7 days` |
| `samples >= min_samples` 且 `!edge_ok` | `No edge` | `100/100 samples, edge after cost below 2%` |
| 其他 | `Collecting` | `37/100 samples` |

**系统结论**：所有心跳 `ok` 时为 `All jobs on schedule`；否则取最差的一个，写 `<job> has not run for <age>`，有错误时附错误首行。

**资金结论**：`$<equity> equity · <signed today> today · <n> open positions`。

## 6. 数据与接口

- Today、Ledger、Markets 全部复用现有接口：`/api/overview`、`/api/exec`、`/api/board`、`/api/crypto`、`/api/chain`、`/api/strategies`、`/api/orders`、`/api/backtests`、`/api/journal`、`/api/llm`。
- `/api/overview` 的 `promotion` 每行增加 `last_activity_at`（该策略最近一笔订单或 forecast 的时间），用于判断 `Idle`。
- `/api/board` 的 `forecast` 增加 `prompt_version` 和 `category`，用于 Markets 的 source 和 category 列。
- 新增 `GET /api/evidence`，只服务 Evidence 页，按需加载：
  - `reliability`：AI 和市场各十个分桶，每桶 `{lo, hi, n, mean_p, hit_rate}`。
  - `skill_series`：按结算周的累计 `{week, n, skill, ci_low, ci_high}`。
  - `divergence`：`|p_ai - m| >= 0.10` 的子集 `{n, brier_ai, brier_market, skill, ci_low, ci_high}`。
  - 数据来自 `outcomes` 关联 `forecasts`，每个 market 只取最早一条 outcome（和 `/api/calibration` 的去重口径一致）。字段是否齐全在实施计划第一步核对。
- 按类别和按来源的拆分直接用 `/api/overview` 里已有的 `ai_edge.pred.by_category` 和 `ai_edge.pred.arms`。
- `/api/calibration` 保留，抽屉删除后前端不再调用。

## 7. 状态

- **加载中**：结论行显示 `Loading…`，表格显示骨架行，不显示 0。
- **无数据**：沿用 `EmptyState`，原因字符串来自接口（`empty_reasons`）。Evidence 各段在 n < 10 时只显示 `Need at least 10 settled markets (have 4)`，不画曲线。
- **接口失败**：该段显示错误信息，其他段照常；状态栏显示错误。
- **缺表或缺列**：新接口和现有接口一样，返回空数据和错误信息，不返回 500。

## 8. 不做的事

- 不换视觉体系、字体、配色。
- 不做中文化。
- 不加新策略，不改交易逻辑。
- 不在 UI 上开放切换实盘（仍只能 CLI 或 SQL）。
- 不做移动端适配。

## 9. 分期

1. **外壳和 Today**：新顶栏、健康灯、运维抽屉、四页签路由；Today 页和 `verdict.ts`；删除 `SystemPulse` 和执行条。后端只加 `promotion.last_activity_at`。
2. **Evidence**：现有证据组件搬入；新增 `/api/evidence`；校准曲线、skill 曲线、分歧案例。
3. **Markets 和 Ledger**：三个 lane 合并为 Markets 子页签；`StrategiesView`、`PortfolioStrip`、Journal 拆进 Ledger 和 Evidence；`/api/board` 加 source 和 category；拆出 `Board.tsx` 里的抽屉。

每期单独可发布。第 1 期发布后旧 lane 暂时仍可通过 Markets 访问。

## 10. 验收与测试

- `verdict.ts` 每条规则有单元测试（覆盖第 5 节每一行）。
- `/api/evidence` 的分桶、累计 skill、分歧子集在 `web/src/board.test.ts` 中用固定数据测试。
- `npm run typecheck`、`npm test` 通过。
- 每期完成后用 `impeccable shot` 在 1440 宽截图检查，并跑 `impeccable detect --changed`。
- 第 1 期验收：首页在一屏内（1440×900）不滚动即可看到三句结论和策略表；顶部只剩一条栏。
- 同步更新 `DESIGN.md` 的 Layout 段：顶栏 + 主区 + 状态栏，健康以健康灯常驻。
