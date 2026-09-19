"""Application configuration.

Everything is read from the environment with the ``RL_`` prefix. Nested
settings use a double underscore, so ``RL_COMPONENTS__EMBEDDER=openai``
selects the embedder implementation.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "ci", "test", "prod"]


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

    @property
    def is_local(self) -> bool:
        return self.app_env == "local"


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
