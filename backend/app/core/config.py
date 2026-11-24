"""Application settings, loaded from environment variables and ``backend/.env``.

Field names are the environment variable names (case-insensitive). The legacy
variable names ``EAOS_HOST``/``EAOS_PORT`` and ``WEIGHT_*`` keep working.
"""
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


_BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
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
