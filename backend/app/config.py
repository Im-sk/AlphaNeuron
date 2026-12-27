from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from env vars (.env supported)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AlphaNeuron"
    data_dir: Path = Path(__file__).resolve().parent.parent / "data"
    database_url: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    price_cache_ttl_seconds: int = 60 * 60       # 60 min — scheduler refreshes every 15 min so cache is always warm
    index_cache_ttl_seconds: int = 5 * 60
    mmi_cache_ttl_seconds: int = 30 * 60
    momentum_cache_ttl_seconds: int = 30 * 60
    momentum_auto_refresh_minutes: int = 15
    delivery_cache_ttl_seconds: int = 6 * 60 * 60
    delivery_auto_refresh_minutes: int = 60
    fundamentals_cache_ttl_seconds: int = 24 * 60 * 60
    fundamentals_auto_refresh_minutes: int = 6 * 60

    # ── External data source toggles ─────────────────────────────────────────
    # Set SCREENER_API_ENABLED=true in .env (or env var) to activate Screener.
    # ARCHITECTURE READY — implementation in fundamentals.py ScreenerSource.
    # STATUS: Disabled by default — site blocked on office network.
    #         Enable from personal Mac / VPN by setting this to true.
    #         When enabled, Screener becomes Tier-1 source for all fundamentals
    #         (PE, ROE, ROCE, margins, growth rates, debt/equity, book value).
    screener_api_enabled: bool = False
    # Quarterly shareholding refreshes once a day; data only changes when a new
    # Shareholding changes quarterly (SEBI filing deadlines: ~21 days after quarter end).
    # TTL = 90 days (one quarter). Weekly scheduler checks if any symbol is past TTL.
    # No 12h interval — that was wasteful. Runs Sunday 09:00 IST instead.
    shareholding_cache_ttl_seconds: int = 90 * 24 * 60 * 60
    sqlite_maintenance_minutes: int = 24 * 60

    # KPI basket cache (Analyze) — hourly-style refresh during NSE cash session.
    kpi_basket_cache_refresh_minutes: int = 60
    kpi_basket_cache_market_hours_only: bool = True
    kpi_basket_cache_start_hour_ist: int = 9
    kpi_basket_cache_start_minute_ist: int = 15
    kpi_basket_cache_end_hour_ist: int = 15
    kpi_basket_cache_end_minute_ist: int = 30
    # Mon–Fri IST: one forced basket-cache rebuild after cash close so Analyze tiles
    # pick up the latest session (interval job is skipped outside the window above).
    kpi_basket_cache_eod_force_enabled: bool = True
    kpi_basket_cache_eod_force_hour_ist: int = 17
    kpi_basket_cache_eod_force_minute_ist: int = 15
    # Default reshuffle cadence served to the UI: "W" | "2W" | "M".
    kpi_basket_default_cadence: str = "W"

    snapshot_hour_ist: int = 16
    snapshot_minute_ist: int = 0

    # First calendar date to trust for portfolio return index (ISO). Earlier NAV rows
    # may be backfilled; chart/WTD clip to this date and rebase to 100 here.
    portfolio_trusted_nav_start: str = "2026-04-01"  # first day rebuilt from the Console tradebook

    # CAPM / Jensen's alpha — annualized risk-free rate for India (approx. G-Sec / T-bill).
    risk_free_rate_annual_pct: float = 6.5

    # Background Kite sync (Mon–Fri IST): pulls holdings + today’s trades for connected accounts.
    kite_auto_sync_enabled: bool = True
    # Run every N minutes; set 0 to disable interval mode and fall back to one-time HH:MM job.
    kite_auto_sync_interval_minutes: int = 1
    # Limit interval sync to market hours in IST.
    kite_auto_sync_market_hours_only: bool = True
    kite_auto_sync_start_hour_ist: int = 9
    kite_auto_sync_start_minute_ist: int = 20
    kite_auto_sync_end_hour_ist: int = 15
    kite_auto_sync_end_minute_ist: int = 45
    # Legacy one-time daily schedule (used only when interval_minutes <= 0).
    kite_auto_sync_hour_ist: int = 10
    kite_auto_sync_minute_ist: int = 15

    # Kite Connect (https://kite.trade/docs/connect/v3/) — set in .env
    kite_api_key: str = ""
    kite_api_secret: str = ""
    # Must match the "Redirect URL" in your Kite developer app (e.g. same host as backend).
    kite_redirect_url: str = "http://127.0.0.1:8000/api/kite/callback"
    # After OAuth, browser is redirected here (e.g. Vite dev or prod URL; query ?kite=ok&account=…).
    kite_post_login_url: str = "http://127.0.0.1:5173"

    # ── Maintenance mode ──────────────────────────────────────────────────────
    # Set MAINTENANCE_MODE=true in .env (or env var) to return HTTP 503 for all
    # non-health endpoints.  The frontend detects 503 and shows the maintenance
    # page automatically. Use this before deployments, DB migrations, etc.
    maintenance_mode: bool = False
    maintenance_message: str = "AlphaNeuron is under scheduled maintenance. We'll be back shortly."

    # App login (local; override via .env in any shared or prod deployment)
    app_auth_username: str = "admin"
    app_auth_password: str = "admin@123"
    # When true, GET /api/auth/login-defaults returns username+password for the login page prefill.
    # Set false before exposing the app beyond trusted localhost.
    app_expose_login_defaults: bool = True
    # Sign JWT; set a long random value if the app is exposed beyond localhost
    auth_jwt_secret: str = "dev-only-change-in-production"
    auth_token_expire_days: int = 7

    def finalized_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        db_path = self.data_dir / "portfolio.db"
        return f"sqlite:///{db_path}"

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
