from pathlib import Path

import pytest

from src.core.config import Settings

REQUIRED_ENV = {
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
    "POSTGRES_DB": "d",
    "POSTGRES_HOST": "h",
    "OLLAMA_HOST": "o",
    "OLLAMA_PORT": "11434",
}


@pytest.fixture
def required_env(monkeypatch):
    for key, value in REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)


def test_models_dir_defaults_to_data_models_mount(required_env, monkeypatch):
    monkeypatch.delenv("MODELS_DIR", raising=False)

    assert Settings(_env_file=None).MODELS_DIR == Path("/data/models")


def test_models_dir_can_be_overridden_by_env(required_env, monkeypatch):
    monkeypatch.setenv("MODELS_DIR", "/srv/gguf")

    assert Settings(_env_file=None).MODELS_DIR == Path("/srv/gguf")
