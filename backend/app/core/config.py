"""Application settings, loaded from environment variables and ``backend/.env``.

Field names are the environment variable names (case-insensitive). The legacy
variable names ``EAOS_HOST``/``EAOS_PORT`` and ``WEIGHT_*`` keep working.
"""
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.keys import parse_keys


_BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,  # a settings error must never echo values (API keys, cloud LLM key)
    )

    ENVIRONMENT: Literal["development", "test", "production"] = "development"

    HOST: str = Field(default="0.0.0.0", validation_alias="EAOS_HOST")
    PORT: int = Field(default=8000, validation_alias="EAOS_PORT")

    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: Literal["text", "json"] = "text"

    # PostgreSQL (asyncpg driver). Defaults match docker-compose.yml for local development only.
    DATABASE_URL: str = "postgresql+asyncpg://eaos:eaos_dev@localhost:5433/eaos"
    TEST_DATABASE_URL: str = "postgresql+asyncpg://eaos:eaos_dev@localhost:5433/eaos_test"
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_ECHO: bool = False

    # Model gateway (D-08). Local-only unless LLM_CLOUD_API_KEY is set.
    LLM_DEFAULT_PROVIDER: Literal["ollama", "cloud"] = "ollama"
    LLM_TIMEOUT_S: float = Field(default=120.0, gt=0, le=600)
    LLM_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"
    # Any OpenAI-compatible chat-completions endpoint (OpenAI, Groq, Together, OpenRouter, vLLM, ...)
    LLM_CLOUD_BASE_URL: str = "https://api.openai.com/v1"
    LLM_CLOUD_API_KEY: SecretStr | None = None
    LLM_CLOUD_MODEL: str | None = None
    # Optional prices (USD per million tokens). Without them cost_usd is recorded as NULL, never guessed.
    LLM_CLOUD_PRICE_IN_PER_MTOK: float | None = Field(default=None, ge=0)
    LLM_CLOUD_PRICE_OUT_PER_MTOK: float | None = Field(default=None, ge=0)

    # OpenTelemetry tracing: none | console | otlp (OTLP/HTTP; endpoint via OTEL_EXPORTER_OTLP_ENDPOINT)
    OTEL_EXPORTER: Literal["none", "console", "otlp"] = "none"
    OTEL_SERVICE_NAME: str = "eaos"

    # API keys (D-12/D-28): "label=key,label2=key2". Empty = authentication disabled (refused in production).
    API_KEYS: SecretStr | None = Field(default=None, validation_alias="EAOS_API_KEYS")
    AUTH_MAX_FAILURES: int = Field(default=10, ge=1, le=1000)
    AUTH_LOCKOUT_S: float = Field(default=60.0, gt=0, le=3600)

    # Synthetic demo datasets served by GET /api/v1/samples
    SAMPLES_DIR: str = str(_BACKEND_DIR.parent / "samples")

    # Comma-separated in the environment, e.g. CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
    CORS_ORIGINS: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Agent selection policy weights (Stage-2 ranking). Must sum to 1.0.
    WEIGHT_CAPABILITY: float = Field(default=0.40, ge=0.0, le=1.0)
    WEIGHT_RELIABILITY: float = Field(default=0.25, ge=0.0, le=1.0)
    WEIGHT_AVAILABILITY: float = Field(default=0.15, ge=0.0, le=1.0)
    WEIGHT_PERFORMANCE: float = Field(default=0.20, ge=0.0, le=1.0)

    # History-derived agent metrics (D-13): rolling window of finished attempts
    # and the Beta(alpha, beta) prior for the success rate (2,2 = neutral 0.5).
    SELECTION_HISTORY_WINDOW: int = Field(default=50, ge=1, le=1000)
    SELECTION_PRIOR_ALPHA: float = Field(default=2.0, gt=0)
    SELECTION_PRIOR_BETA: float = Field(default=2.0, gt=0)
    # D-32. greedy: always the highest expected score (never tries an agent it ranks lower, so it cannot learn
    # about it). thompson: reliability is sampled from each agent's Beta posterior, so uncertain agents are
    # sometimes tried and the choice converges on the agent that actually succeeds.
    SELECTION_STRATEGY: Literal["greedy", "thompson"] = "thompson"
    # Running instances of every built-in agent (like replicas of a service): each capability then has
    # AGENT_INSTANCES candidates for selection and failover. 1 = a single instance.
    AGENT_INSTANCES: int = Field(default=2, ge=1, le=4)

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("LOG_LEVEL")
    @classmethod
    def _normalise_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid LOG_LEVEL '{value}'")
        return level

    @model_validator(mode="after")
    def _keys_valid_and_required_in_production(self) -> "Settings":
        raw = self.API_KEYS.get_secret_value() if self.API_KEYS is not None else ""
        keys = parse_keys(raw)  # raises ValueError for short keys / duplicate labels
        if self.ENVIRONMENT == "production" and not keys:
            raise ValueError("EAOS_API_KEYS must be set when ENVIRONMENT=production "
                             "(generate one with: python -m app.core.auth)")
        return self

    @model_validator(mode="after")
    def _weights_sum_to_one(self) -> "Settings":
        total = (
            self.WEIGHT_CAPABILITY
            + self.WEIGHT_RELIABILITY
            + self.WEIGHT_AVAILABILITY
            + self.WEIGHT_PERFORMANCE
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"selection weights must sum to 1.0 (got {total:.4f})")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
