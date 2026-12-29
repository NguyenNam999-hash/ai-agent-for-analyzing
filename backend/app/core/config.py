from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_ONLY_MARKERS = ("replace-with", "change-me", "dev-only", "secret")


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=(".env", ".llm.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Lattice Auth Dashboard"
    app_env: Literal["development", "test", "production"] = "development"
    secret_key: str = "dev-only-change-me-before-production-0123456789abcdef"
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 14
    database_url: str = "postgresql+psycopg://app_user:change-me@localhost:5432/app_db"
    frontend_origins: str = "http://localhost:5173"
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_domain: str | None = None
    refresh_cookie_name: str = "refresh_token"
    log_level: str = "INFO"

    # --- Analytics agent -------------------------------------------------
    # LLM_* values are read from backend/.llm.env (see .llm.env.example).
    llm_provider: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "deepseek-v4.1-flash"
    llm_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    llm_reasoning_effort: str = "high"

    agent_enabled: bool = False
    agent_database_url: str | None = None
    agent_dataset_version: str = "retail_vn_online_retail_ii@1.0.0"
    agent_model_variant: str = "low"
    agent_model_timeout_seconds: int = 120
    agent_model_max_retries: int = 2
    agent_max_steps: int = 32
    agent_max_tool_calls: int = 30
    agent_max_repairs: int = 3
    agent_max_followups: int = 2
    agent_max_policy_violations: int = 3
    agent_run_timeout_seconds: int = 300
    agent_sql_timeout_ms: int = 5000
    agent_sql_max_rows: int = 200
    agent_max_result_bytes: int = 65536
    agent_max_concurrent_runs: int = 2
    agent_max_active_runs_per_user: int = 1
    agent_max_runs_per_hour_per_user: int = 10
    agent_max_input_tokens_per_run: int = 300_000
    agent_max_output_tokens_per_call: int = 32768
    agent_max_output_tokens_data_analyst: int = 16_384
    agent_max_output_tokens_insight: int = 32_768
    agent_max_output_tokens_report: int = 32_768
    agent_max_output_tokens_quality: int = 16_384
    agent_max_run_sql_calls: int = 4
    agent_run_cost_limit_usd: float = 0.05
    agent_orchestrator: Literal["legacy_loop", "langgraph_multi_agent"] = "langgraph_multi_agent"
    agent_graph_version: str = "graph-v2"
    agent_agents_version: str = "agents-v2"
    agent_guardrails_version: str = "guardrails-v2"
    agent_prompt_version: str = "prompt-v2.4"
    agent_tools_version: str = "tools-v1"
    agent_checkpointer: Literal["memory", "postgres"] = "postgres"
    agent_checkpointer_schema: str = "agent_runtime"
    agent_max_graph_steps: int = 60
    agent_checkpoint_retention_days: int = 14
    agent_event_retention_days: int = 90
    langfuse_enabled: bool = False
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str | None = None
    langfuse_base_url: str | None = None
    langfuse_environment: str | None = None
    langfuse_sample_rate: float = 1.0
    agent_trace_content_mode: Literal["metadata", "redacted", "full"] = "redacted"
    agent_trace_flush_timeout_seconds: float = 2.0
    agent_pricing_input_per_m: float = 0.15
    agent_pricing_cache_read_per_m: float = 0.003
    agent_pricing_output_per_m: float = 0.60

    @field_validator("access_token_expire_minutes")
    @classmethod
    def _access_expiry_range(cls, value: int) -> int:
        if not 1 <= value <= 120:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 120.")
        return value

    @field_validator("refresh_token_expire_days")
    @classmethod
    def _refresh_expiry_range(cls, value: int) -> int:
        if not 1 <= value <= 90:
            raise ValueError("REFRESH_TOKEN_EXPIRE_DAYS must be between 1 and 90.")
        return value

    @field_validator("agent_checkpoint_retention_days", "agent_event_retention_days")
    @classmethod
    def _retention_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("Retention days must be non-negative.")
        return value

    @field_validator("secret_key")
    @classmethod
    def _secret_strength(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long.")
        return value

    @model_validator(mode="after")
    def _validate_combinations(self) -> "Settings":
        if not self.frontend_origin_list:
            raise ValueError("FRONTEND_ORIGINS must list at least one origin.")
        for origin in self.frontend_origin_list:
            if origin == "*" or not origin.startswith(("http://", "https://")):
                raise ValueError("Each FRONTEND_ORIGINS entry must be an explicit http(s) origin.")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true when COOKIE_SAMESITE=none.")

        if self.app_env == "production":
            lowered = self.secret_key.lower()
            if any(marker in lowered for marker in _DEV_ONLY_MARKERS):
                raise ValueError("SECRET_KEY still contains a development placeholder.")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production.")
            if self.cookie_samesite == "none" and not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production.")
            if any(not origin.startswith("https://") for origin in self.frontend_origin_list):
                raise ValueError("FRONTEND_ORIGINS must use https:// in production.")
        return self

    @property
    def frontend_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.frontend_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def refresh_cookie_max_age(self) -> int:
        return self.refresh_token_expire_days * 24 * 60 * 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
