# Fathom live/paper exec runner (Fly Machines / Oracle / any Docker host)
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN apt-get update \
  && apt-get install -y --no-install-recommends ca-certificates \
  && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --upgrade pip \
  && pip install ".[live]"

# Defaults: paper loop (safe). Override with EXEC_ARGS for live.
ENV EXEC_ARGS="--mode paper --strategies cex_ma,pred_edge --loop" \
    EXEC_LIVE_ENABLED=0 \
    BINANCE_TESTNET=1

CMD ["sh", "-c", "exec fathom-exec $EXEC_ARGS"]
