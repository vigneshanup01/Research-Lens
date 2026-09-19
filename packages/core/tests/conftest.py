"""Tests read defaults, not the developer's machine."""

import os

import pytest
from researchlens_core.config import get_settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("RL_"):
            monkeypatch.delenv(key, raising=False)
    # Settings reads .env relative to the CWD; point it somewhere empty.
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
