from researchlens_core.config import Settings, get_settings


def test_defaults_are_usable_without_any_env():
    settings = Settings()
    assert settings.app_env == "local"
    assert settings.embedding_dim == 768
    assert settings.components.embedder == "hash"


def test_env_prefix_and_nested_delimiter(monkeypatch):
    monkeypatch.setenv("RL_APP_ENV", "ci")
    monkeypatch.setenv("RL_EMBEDDING_DIM", "384")
    monkeypatch.setenv("RL_COMPONENTS__LLM", "anthropic")

    settings = Settings()
    assert settings.app_env == "ci"
    assert settings.embedding_dim == 384
    assert settings.components.llm == "anthropic"
    # Unset nested fields keep their defaults.
    assert settings.components.embedder == "hash"


def test_get_settings_is_cached():
    assert get_settings() is get_settings()
