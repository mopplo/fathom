from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # GitHub Actions expands unset vars to "" which would override defaults;
    # ignore empty env values so Field(default=...) still applies.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
        populate_by_name=True,
    )

    database_url: str = Field(
        default="postgresql://postgres:postgres@127.0.0.1:54322/postgres",
        alias="DATABASE_URL",
    )

    polymarket_gamma_base: str = Field(
        default="https://gamma-api.polymarket.com",
        alias="POLYMARKET_GAMMA_BASE",
    )
    polymarket_clob_base: str = Field(
        default="https://clob.polymarket.com",
        alias="POLYMARKET_CLOB_BASE",
    )
    cex_klines_base: str = Field(
        default="https://api.binance.com",
        alias="CEX_KLINES_BASE",
    )

    # LLM provider (OpenCode Go or OpenAI-compatible e.g. OpenRouter).
    # Put OpenRouter key in OPENCODE_API_KEY; set OPENCODE_GO_BASE to
    # https://openrouter.ai/api/v1 and OPENCODE_CHAT_MODEL to a free model.
    opencode_api_key: str = Field(default="", alias="OPENCODE_API_KEY")
    opencode_go_base: str = Field(
        default="https://opencode.ai/inference/go",
        alias="OPENCODE_GO_BASE",
    )
    opencode_decision_model: str = Field(default="jev-1.14", alias="OPENCODE_DECISION_MODEL")
    opencode_chat_model: str = Field(default="kimi-k3", alias="OPENCODE_CHAT_MODEL")
    llm_daily_budget_usd: float = Field(default=2.0, alias="LLM_DAILY_BUDGET_USD")
    llm_max_estimates_per_run: int = Field(default=4, alias="LLM_MAX_ESTIMATES_PER_RUN")
    llm_user_agent: str = Field(default="fathom-research/0.1", alias="LLM_USER_AGENT")
    # Skip OpenCode systemone triage (always estimate). Auto-on for OpenRouter.
    llm_skip_triage: bool = Field(default=False, alias="LLM_SKIP_TRIAGE")
    llm_http_referer: str = Field(default="https://fathom.mopplo.com", alias="LLM_HTTP_REFERER")
    llm_app_title: str = Field(default="Fathom", alias="LLM_APP_TITLE")

    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")
    telegram_webhook_secret: str = Field(default="", alias="TELEGRAM_WEBHOOK_SECRET")

    bankroll_usd: float = Field(default=500.0, alias="BANKROLL_USD")
    kelly_fraction: float = Field(default=0.25, alias="KELLY_FRACTION")
    max_risk_per_trade_pct: float = Field(default=0.02, alias="MAX_RISK_PER_TRADE_PCT")
    max_total_exposure_pct: float = Field(default=0.6, alias="MAX_TOTAL_EXPOSURE_PCT")
    max_unresolved_exposure_pct: float = Field(default=0.5, alias="MAX_UNRESOLVED_EXPOSURE_PCT")

    min_liquidity: float = Field(default=2000.0, alias="MIN_LIQUIDITY")
    min_volume_24h: float = Field(default=1000.0, alias="MIN_VOLUME_24H")
    max_spread: float = Field(default=0.08, alias="MAX_SPREAD")
    min_price: float = Field(default=0.15, alias="MIN_PRICE")
    max_price: float = Field(default=0.85, alias="MAX_PRICE")
    min_hours_to_end: float = Field(default=6.0, alias="MIN_HOURS_TO_END")
    max_hours_to_end: float = Field(default=2160.0, alias="MAX_HOURS_TO_END")
    category_blacklist: str = Field(default="", alias="CATEGORY_BLACKLIST")
    # Price BTC/ETH threshold markets with a volatility model instead of the LLM.
    quant_price_markets_enabled: bool = Field(default=True, alias="QUANT_PRICE_MARKETS_ENABLED")
    # PRED A/B: half the markets are estimated without seeing the market price.
    pred_ab_enabled: bool = Field(default=True, alias="PRED_AB_ENABLED")
    # Which arm drives trades and calibration: "informed" (sees the price) or "blind".
    pred_prompt_variant: str = Field(default="informed", alias="PRED_PROMPT_VARIANT")
    # When set, calibration only counts forecasts made by this model. Empty = any model.
    pred_calibration_model: str = Field(default="", alias="PRED_CALIBRATION_MODEL")

    scan_target_markets: int = Field(default=40, alias="SCAN_TARGET_MARKETS")
    scan_max_pages: int = Field(default=5, alias="SCAN_MAX_PAGES")
    scan_page_size: int = Field(default=100, alias="SCAN_PAGE_SIZE")

    snapshot_retention_days: int = Field(default=7, alias="SNAPSHOT_RETENTION_DAYS")
    forecast_cooldown_hours: float = Field(default=24.0, alias="FORECAST_COOLDOWN_HOURS")
    strategy_polymarket: str = Field(default="polymarket_prob", alias="STRATEGY_POLYMARKET")
    strategy_cex_paper: str = Field(default="cex_ma_paper", alias="STRATEGY_CEX_PAPER")
    strategy_version: str = Field(default="v0.1.0", alias="STRATEGY_VERSION")

    paper_fee_rate: float = Field(default=0.001, alias="PAPER_FEE_RATE")
    paper_slippage_bps: float = Field(default=5.0, alias="PAPER_SLIPPAGE_BPS")
    paper_ma_fast: int = Field(default=20, alias="PAPER_MA_FAST")
    paper_ma_slow: int = Field(default=50, alias="PAPER_MA_SLOW")
    paper_symbols: str = Field(default="BTCUSDT,ETHUSDT", alias="PAPER_SYMBOLS")
    paper_notional_usd: float = Field(default=50.0, alias="PAPER_NOTIONAL_USD")

    pred_edge_min: float = Field(default=0.08, alias="PRED_EDGE_MIN")
    pred_edge_min_hours: float = Field(default=24.0, alias="PRED_EDGE_MIN_HOURS")
    pred_edge_max_notional_usd: float = Field(default=25.0, alias="PRED_EDGE_MAX_NOTIONAL_USD")

    exec_live_enabled: bool = Field(default=False, alias="EXEC_LIVE_ENABLED")
    exec_live_min_paper_days: int = Field(default=30, alias="EXEC_LIVE_MIN_PAPER_DAYS")
    exec_live_min_closed_trades: int = Field(default=5, alias="EXEC_LIVE_MIN_CLOSED_TRADES")
    exec_live_max_order_usd: float = Field(default=100.0, alias="EXEC_LIVE_MAX_ORDER_USD")
    exec_live_tick_seconds: int = Field(default=60, alias="EXEC_LIVE_TICK_SECONDS")

    binance_api_key: str = Field(default="", alias="BINANCE_API_KEY")
    binance_api_secret: str = Field(default="", alias="BINANCE_API_SECRET")
    binance_testnet: bool = Field(default=True, alias="BINANCE_TESTNET")

    chain_scan_seconds: int = Field(default=300, alias="CHAIN_SCAN_SECONDS")
    chain_min_liquidity: float = Field(default=50_000.0, alias="CHAIN_MIN_LIQUIDITY")
    chain_volume_spike_ratio: float = Field(default=3.0, alias="CHAIN_VOLUME_SPIKE_RATIO")
    chain_price_move_m5_pct: float = Field(default=8.0, alias="CHAIN_PRICE_MOVE_M5_PCT")
    chain_max_pairs: int = Field(default=80, alias="CHAIN_MAX_PAIRS")

    @model_validator(mode="after")
    def _register_log_secrets(self) -> "Settings":
        from fathom.core.redact import register_secret

        register_secret(self.telegram_bot_token)
        return self

    @property
    def blacklist_categories(self) -> set[str]:
        if not self.category_blacklist.strip():
            return set()
        return {c.strip().lower() for c in self.category_blacklist.split(",") if c.strip()}

    @property
    def paper_symbol_list(self) -> list[str]:
        return [s.strip().upper() for s in self.paper_symbols.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
