"""Application configuration.

Everything is read from the environment with the ``RL_`` prefix. Nested
settings use a double underscore, so ``RL_COMPONENTS__EMBEDDER=openai``
selects the embedder implementation.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "ci", "test", "prod"]

# Usable only outside prod; the validator below refuses it there.
_DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me"


class ComponentSettings(BaseModel):
    """Which implementation backs each swappable interface.

    The values are registry keys — see ``researchlens_core.components``.
    Swapping a model means changing one of these strings, not the app.
    """

    embedder: str = "hash"
    reranker: str = "identity"
    text_classifier: str = "heuristic"
    image_classifier: str = "stub"
    extractor: str = "regex"
    vlm: str = "stub"
    llm: str = "echo"
    ocr: str = "stub"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RL_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: AppEnv = "local"
    service_name: str = "researchlens"

    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+psycopg://researchlens:researchlens@localhost:5432/researchlens"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_echo: bool = False

    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "researchlens"
    s3_secret_key: str = "researchlens"
    s3_bucket: str = "researchlens"
    s3_region: str = "us-east-1"

    components: ComponentSettings = Field(default_factory=ComponentSettings)

    # Dimensionality of the vectors stored in the embeddings table. Changing it
    # requires a migration, so it is deliberately a single global knob.
    embedding_dim: int = 768

    # --- Auth -----------------------------------------------------------------
    jwt_secret: SecretStr = SecretStr(_DEV_JWT_SECRET)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 14 * 24 * 60 * 60
    refresh_cookie_name: str = "rl_refresh"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # --- Uploads --------------------------------------------------------------
    upload_max_bytes: int = 50 * 1024 * 1024
    upload_max_pages: int = 500

    # --- Pipeline -------------------------------------------------------------
    pipeline_max_retries: int = 3
    pipeline_retry_backoff_seconds: float = 2.0
    # The Phase 1 stages are placeholders; a short pause makes progress visible.
    pipeline_stage_delay_seconds: float = 1.0
    # A stage left "running" longer than this is presumed dead (worker crash)
    # and may be claimed again by a redelivered task.
    pipeline_stale_after_seconds: int = 30 * 60

    @model_validator(mode="after")
    def _no_dev_secret_in_prod(self) -> Settings:
        if self.app_env == "prod" and self.jwt_secret.get_secret_value() == _DEV_JWT_SECRET:
            raise ValueError("RL_JWT_SECRET must be set in prod")
        return self

    @property
    def is_local(self) -> bool:
        return self.app_env == "local"

    @property
    def secure_cookies(self) -> bool:
        """Cookies need HTTPS everywhere except local development and tests."""
        return self.app_env not in ("local", "test", "ci")


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
