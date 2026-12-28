"""Settings read from environment variables (and a ``.env`` file if present)."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.agents.llm_client import AgentConfig

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Backend settings. See ``.env.example`` in the repo root for descriptions."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", REPO_ROOT / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    session_token_secret: str = "dev-only-change-me"
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    max_concurrent_sessions: int = 3
    # Public deployments: only signed-in accounts may start sessions with AI agents or real-model
    # Lab runs, so anonymous visitors can't spend the model budget.
    require_account_for_ai: bool = False
    # Set on a public server: refuses to start with the development token secret.
    public_deployment: bool = False
    max_session_duration_s: int = 1800
    tick_ms: int = 100
    idle_session_timeout_s: int = 1800
    persistence: str = "memory"
    llm_provider: str = "mock"
    llm_api_key: str = ""
    llm_model_fast: str = ""
    llm_model_smart: str = ""
    llm_base_url: str = ""
    llm_auth_header: str = "bearer"
    # US$ per million tokens; defaults are DeepSeek V4 Flash (OpenRouter list price, Dec 2026)
    llm_price_in: float = 0.065
    llm_price_out: float = 0.18
    llm_session_budget_usd: float = 0.50
    llm_daily_budget_usd: float = 3.00
    llm_timeout_s: float = 30.0
    llm_max_output_tokens: int = 1500
    agent_decision_interval_s: float = 8.0

    def agent_config(self) -> AgentConfig:
        """LLM settings for sessions."""
        return AgentConfig(
            provider=self.llm_provider.strip().lower(),
            api_key=self.llm_api_key.strip(),
            model_fast=self.llm_model_fast.strip(),
            model_smart=self.llm_model_smart.strip(),
            base_url=self.llm_base_url.strip(),
            auth_header=self.llm_auth_header.strip().lower(),
            price_in_per_m=self.llm_price_in,
            price_out_per_m=self.llm_price_out,
            session_budget_usd=self.llm_session_budget_usd,
            daily_budget_usd=self.llm_daily_budget_usd,
            decision_interval_s=self.agent_decision_interval_s,
            timeout_s=self.llm_timeout_s,
            max_output_tokens=self.llm_max_output_tokens,
        )

    @property
    def origins(self) -> list[str]:
        """CORS origins as a list."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]


DEV_SECRET = "dev-only-change-me"
SECRET_FILE = Path(__file__).resolve().parents[1] / "data" / "server_secret"


def server_secret(path: Path | None = None) -> str:
    """A random signing secret kept on disk: made on first start, readable only by the server."""
    path = path or SECRET_FILE
    if path.exists():
        value = path.read_text().strip()
        if len(value) >= 32:
            return value
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(48)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value)
    tmp.chmod(0o600)
    tmp.replace(path)
    return value


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance.

    On a public deployment with no SESSION_TOKEN_SECRET set, the server generates its own secret
    and keeps it in the data folder, so tokens stay valid across restarts.
    """
    settings = Settings()
    if settings.public_deployment and settings.session_token_secret == DEV_SECRET:
        settings.session_token_secret = server_secret()
    return settings
