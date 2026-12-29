# 部署执行进程（Fly.io 或 Oracle Cloud）

Paper 可以继续放在 GitHub Actions。本文说明如何跑一个**常驻**进程：

```bash
fathom-exec --mode paper --strategies cex_ma,crypto_tsmom_daily,pred_edge --loop
# 之后再开：
fathom-exec --live --strategies crypto_tsmom_daily --loop
```

部署前按文件名顺序在 Supabase 执行尚未应用的 `supabase/migrations`。看板或接口有改动时，同时部署 Cloudflare Worker。

## 怎么选

| | Fly.io | Oracle Always Free |
|--|--------|---------------------|
| 上手 | 低（`fly deploy`） | 中（自己开 VM + systemd） |
| 费用 | Free 计划**绑卡**后约 $2–5/月可常驻；不绑卡约 5 分钟就停 | 能抢到配额则真免费（ARM/AMD） |
| 区域 | 选 `nrt` / `sin` / `fra`（Binance 尽量避开美区） | 选非美区可用区域 |
| 适合 | 想快点上线 | 想长期零月费 |

**建议：** 先用 **Fly 跑 paper 循环**（先别放 Binance key）。通过 paper 门槛 + testnet 后再开 live。若嫌 Fly 要绑卡，再上 Oracle。

---

## 当前策略

| 策略 | 用途 |
|------|------|
| `crypto_tsmom_daily` | 主要策略。20、30、60 天日线趋势信号等权，每天 UTC 00:01 后运行一次，运行记录保存在 `exec_daily_runs`。本金 $200，单笔上限 $100，每日亏损上限 $20。 |
| `cex_ma` | 旧移动平均策略，只平仓。 |
| `pred_edge` | Polymarket 模拟研究，使用固定免费模型和 v0.3.0 提示词，不支持实盘。 |

## 共用环境变量

从 [`.env.example`](../.env.example) 复制。最少需要：

```bash
DATABASE_URL=postgresql://...   # Supabase Session 池化地址即可
EXEC_LIVE_ENABLED=0
BINANCE_TESTNET=1
# 只跑 paper 时先不要填 Binance key
```

Live（以后）：

```bash
EXEC_LIVE_ENABLED=1
BINANCE_API_KEY=...
BINANCE_API_SECRET=...
BINANCE_TESTNET=1              # 验证前一直开 testnet
EXEC_ARGS=--live --strategies crypto_tsmom_daily --loop
```

开 live 前还要改库：

```sql
UPDATE exec_controls
SET mode = 'live', max_order_usd = 100, daily_loss_limit_usd = 20
WHERE strategy = 'crypto_tsmom_daily';
```

开 live 前运行 `python -m fathom.exec.live_gate`，确认 `ready` 为 `true`。门槛包括：全期回测验证通过、当前模拟评估满 30 天、至少 5 次完整平仓、成交偏差中位数不超过 0.2%。看板读取同一份 `exec_live_gates` 结果。

实盘使用价格偏差最多 0.5% 的 IOC 限价单。订单状态未知时，系统按 `client_order_id` 查询，确认前该策略不会继续下单。首次实盘对账会记录 Binance 账户余额作为基准，建议使用专用账户。余额、持仓或成交不一致，以及累计亏损达到 20% 时，策略会停机并发送 Telegram 通知。对账的只读请求失败时本轮暂停交易，连续失败 15 分钟才通知，恢复后自动继续。

急停照旧：Telegram `/kill`，或看板 `POST /api/controls`（下一 tick 生效）。

---

## A. Fly.io

### 1. 安装 CLI 并登录

```bash
# macOS
brew install flyctl
fly auth login
```

### 2. 创建应用并写入 secrets

在仓库根目录（使用 [`Dockerfile`](../Dockerfile) + [`fly.toml`](../fly.toml)）：

```bash
# 可先改 fly.toml 里的 app 名 / 区域（默认 app=fathom-exec，region=nrt）
fly apps create fathom-exec   # 若 app 名已被你占用可跳过

fly secrets set \
  DATABASE_URL="postgresql://postgres.PROJECT:PASSWORD@aws-0-REGION.pooler.supabase.com:6543/postgres" \
  EXEC_LIVE_ENABLED=0 \
  BINANCE_TESTNET=1 \
  EXEC_ARGS="--mode paper --strategies cex_ma,crypto_tsmom_daily,pred_edge --loop"
```

### 3. 只部署一台 Machine（不要 HA）

```bash
fly deploy --ha=false
fly status
fly logs
```

`--ha=false` = 单机（Free 最多约 3 台；默认 deploy 往往会起 2 台）。

### 4. 切到 live（准备好再做）

```bash
fly secrets set \
  EXEC_LIVE_ENABLED=1 \
  BINANCE_API_KEY="..." \
  BINANCE_API_SECRET="..." \
  BINANCE_TESTNET=1 \
  EXEC_ARGS="--live --strategies crypto_tsmom_daily --loop"

fly deploy --ha=false   # 或 fly machines restart -a fathom-exec
```

### 5. 注意

- Free **不绑卡**：机器连续跑约 5 分钟会被停，循环任务基本不可用。要常驻请绑卡拿每月约 $5 额度。
- `fly.toml` 里最小规格是 `shared-cpu-1x` / 256MB（便宜区域大约 $2+/月）。
- 故意没有 HTTP 服务，不要把这个进程挂公网 URL。
- 不用时：`fly machine stop`，或 `fly apps destroy`。

---

## B. Oracle Cloud Always Free

### 1. 创建虚拟机

1. Oracle Cloud → Compute → Instances → Create。
2. 有配额优先 **Ampere (ARM)** Always Free，否则用 x86 micro。
3. 镜像：Ubuntu 22.04 / 24.04。
4. 区域：若要跑 Binance live，尽量非美区（首尔 / 东京 / 法兰克福等，以你租户能开的为准）。
5. 配 SSH 公钥；出站默认即可。执行进程**不必**开入站端口。

### 2. 在 VM 上安装 Fathom

```bash
sudo useradd -m -s /bin/bash fathom
sudo mkdir -p /opt/fathom
sudo chown fathom:fathom /opt/fathom

# 切换到 fathom 用户
sudo -u fathom -i
cd /opt/fathom
git clone https://github.com/mopplo/fathom.git .
# 或用 scp/rsync 同步代码

curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv venv .venv
uv sync --extra live
cp .env.example .env
# 编辑 .env：DATABASE_URL、EXEC_*；live 时再填 Binance key
```

### 3. systemd

```bash
sudo cp /opt/fathom/deploy/oracle/fathom-exec.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now fathom-exec
sudo journalctl -u fathom-exec -f
```

不改 unit 文件、用 drop-in 开 live：

```bash
sudo mkdir -p /etc/systemd/system/fathom-exec.service.d
sudo tee /etc/systemd/system/fathom-exec.service.d/live.conf <<'EOF'
[Service]
Environment=EXEC_ARGS=--live --strategies crypto_tsmom_daily --loop
EOF
# 确认 /opt/fathom/.env 里已有 EXEC_LIVE_ENABLED=1 和 Binance key
sudo systemctl daemon-reload
sudo systemctl restart fathom-exec
```

### 4. 更新代码

```bash
cd /opt/fathom
git pull
uv sync --extra live
sudo systemctl restart fathom-exec
```

### 可选：Oracle 上用 Docker

与 Fly 同一镜像：

```bash
docker build -t fathom-exec .
docker run -d --name fathom-exec --restart unless-stopped \
  --env-file /opt/fathom/.env \
  -e EXEC_ARGS="--mode paper --strategies cex_ma,crypto_tsmom_daily,pred_edge --loop" \
  fathom-exec
```

---

## 冒烟检查

1. Supabase `job_runs` 大约每分钟出现 `exec_paper` 或 `exec_live`；约每 5 分钟出现 `chain_scan`。
2. 看板 Overview 心跳：scan / exec / settle / chain；CHAIN 轨有 pairs/signals。
3. 看板 EXEC 条有更新；EXEC tape 能看到下单 / 拒单。
4. Telegram `/status` 能列出策略；`/kill` 后 `halted=true`。
5. Live testnet：币安测试网有成交，reconcile 不误杀停机。

每次部署前在 Supabase 按顺序执行尚未应用的迁移，再部署 Worker 并运行 `fly deploy --ha=false`。Fly secrets 会覆盖 `fly.toml` 中的同名环境变量；如果以前把 `EXEC_ARGS` 或 `OPENCODE_CHAT_MODEL` 设为 secret，需要同步更新。

## 调度分工

每个策略的运行间隔写在 `config/strategies.toml` 的 `cadence_seconds`。`fathom-exec --loop` 只跑到期的策略，并用 Postgres advisory lock 避免和另一次运行撞车。`crypto_tsmom_daily` 对齐 UTC 日线收盘，重启后不会重复运行当天已完成的任务。

- Fly 常驻进程运行模拟交易、CHAIN 扫描，并定期采集历史行情和扫描 Polymarket。
- GitHub Actions 运行 settle，并可补充运行 scan、history 和 paper 执行。

## 不在本文范围

- 把 scan / settle 从 GHA 迁走（以后可选）。
- 给这个 runner 再挂 HTTP API（不需要；Worker 已直连 Supabase）。
