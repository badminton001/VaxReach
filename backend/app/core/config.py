"""Application settings: every value comes from environment variables.

``.env`` in the repository root is read for local development; real environment
variables take precedence. Variable names are documented in ``.env.example``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- model providers (see app.core.providers) ---
    # Kept as plain strings: an unknown provider name must not stop the service
    # from starting; /health reports it instead.
    llm_provider: str = "deepseek"
    embedding_provider: str = "dashscope"
    deepseek_api_key: SecretStr | None = None
    dashscope_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    llm_model: str = ""
    llm_base_url: str = ""
    embedding_model: str = ""
    embedding_base_url: str = ""

    # --- database ---
    mongodb_uri: str = "mongodb://localhost:27017/?directConnection=true"
    mongodb_db: str = "vaxreach"
    mongodb_timeout_ms: int = 2000

    # --- agent ---
    # Base URL of the prediction API the agent's prediction tool calls, e.g.
    # http://backend:8000. Empty: the tool calls this service's own /api/v1/predict
    # in-process (same routes and validation, no network hop).
    prediction_api_url: str = ""
    # Upper bound on one agent run, in seconds.
    agent_timeout_s: float = 150.0
    # Agent runs handled at the same time; one more request gets 429 agent_busy at
    # once instead of queueing towards the time limit.
    agent_max_concurrency: int = Field(4, ge=1)
    # Question answering and knowledge-base searches handled at the same time; one
    # more gets 429 qa_busy / search_busy.
    qa_max_concurrency: int = Field(8, ge=1)
    search_max_concurrency: int = Field(16, ge=1)

    # --- service ---
    log_level: str = "INFO"
    # Comma-separated list of origins allowed to call the API from a browser.
    # The front end normally proxies requests server-side, so this is only
    # needed for local development.
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
