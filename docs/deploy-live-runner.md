# 部署执行进程（Fly.io 或 Oracle Cloud）

Paper 可以继续放在 GitHub Actions。本文说明如何跑一个**常驻**进程：

```bash
fathom-exec --mode paper --strategies cex_ma,pred_edge --loop
# 之后再开：
fathom-exec --live --strategies cex_ma --loop
```

Cloudflare Worker + Supabase 不用动。这台机器只负责定时 tick 循环。

## 怎么选

| | Fly.io | Oracle Always Free |
|--|--------|---------------------|
| 上手 | 低（`fly deploy`） | 中（自己开 VM + systemd） |
| 费用 | Free 计划**绑卡**后约 $2–5/月可常驻；不绑卡约 5 分钟就停 | 能抢到配额则真免费（ARM/AMD） |
| 区域 | 选 `nrt` / `sin` / `fra`（Binance 尽量避开美区） | 选非美区可用区域 |
| 适合 | 想快点上线 | 想长期零月费 |

**建议：** 先用 **Fly 跑 paper 循环**（先别放 Binance key）。通过 paper 门槛 + testnet 后再开 live。若嫌 Fly 要绑卡，再上 Oracle。

---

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
EXEC_ARGS=--live --strategies cex_ma --loop
```

开 live 前还要改库：

```sql
UPDATE exec_controls
SET mode = 'live', max_order_usd = 10, daily_loss_limit_usd = 5
WHERE strategy = 'cex_ma_paper';
```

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
  EXEC_ARGS="--mode paper --strategies cex_ma,pred_edge --loop"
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
  EXEC_ARGS="--live --strategies cex_ma --loop"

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
Environment=EXEC_ARGS=--live --strategies cex_ma --loop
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
  -e EXEC_ARGS="--mode paper --strategies cex_ma,pred_edge --loop" \
  fathom-exec
```

---

## 冒烟检查

1. Supabase `job_runs` 大约每分钟出现 `exec_paper` 或 `exec_live`；约每 5 分钟出现 `chain_scan`。
2. 看板 Overview 心跳：scan / exec / settle / chain；CHAIN 轨有 pairs/signals。
3. 看板 EXEC 条有更新；EXEC tape 能看到下单 / 拒单。
4. Telegram `/status` 能列出策略；`/kill` 后 `halted=true`。
5. Live testnet：币安测试网有成交，reconcile 不误杀停机。

上线 v0.4 前在 Supabase 执行 `supabase/migrations/20261215000000_chain.sql`，并 redeploy Worker + `fly deploy --ha=false`。

## 调度分工

每个策略的运行间隔写在 `config/strategies.toml` 的 `cadence_seconds`。`fathom-exec --loop` 只跑到期的策略，并用 Postgres advisory lock 避免和另一次运行撞车。

- GitHub Actions 继续跑慢任务：scan、settle，以及小时级的 `cex_ma` / `pred_edge` paper。
- Fly 常驻进程只留给以后对延迟敏感的策略（新闻、做市）。在那之前，Fly 上的 `--loop` 可以继续跑 paper，锁会让重叠的一次直接跳过。

## 不在本文范围

- 把 scan / settle 从 GHA 迁走（以后可选）。
- 给这个 runner 再挂 HTTP API（不需要；Worker 已直连 Supabase）。
