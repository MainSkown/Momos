import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"

pytestmark = pytest.mark.skipif(
    shutil.which("docker") is None or not COMPOSE_FILE.exists(),
    reason="needs the docker CLI and the repo-root docker-compose.yml",
)

ENV = {
    "POSTGRES_USER": "sentinel_user",
    "POSTGRES_PASSWORD": "sentinel_password",
    "POSTGRES_DB": "sentinel_db",
    "POSTGRES_HOST": "sentinel-host",
    "POSTGRES_PORT": "6543",
    "OLLAMA_HOST": "sentinel-ollama",
    "OLLAMA_PORT": "9999",
}


def _render(env_file: Path) -> dict:
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", str(env_file),
         "config", "--format", "json"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_db_credentials_come_from_env_file(tmp_path):
    env_file = tmp_path / "env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))

    db_env = _render(env_file)["services"]["db"]["environment"]

    assert db_env["POSTGRES_USER"] == "sentinel_user"
    assert db_env["POSTGRES_PASSWORD"] == "sentinel_password"
    assert db_env["POSTGRES_DB"] == "sentinel_db"


def test_backend_receives_env_file_values(tmp_path):
    env_file = tmp_path / "env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))

    backend_env = _render(env_file)["services"]["momos-backend"]["environment"]

    assert backend_env["POSTGRES_HOST"] == "sentinel-host"
    assert backend_env["OLLAMA_PORT"] == "9999"


def test_backend_mounts_local_models_read_only(tmp_path):
    env_file = tmp_path / "env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))

    volumes = _render(env_file)["services"]["momos-backend"]["volumes"]
    models_mounts = [v for v in volumes if v["target"] == "/data/models"]

    assert len(models_mounts) == 1
    mount = models_mounts[0]
    assert mount["source"].endswith("data/models")
    assert mount["read_only"] is True


def test_missing_credentials_fail_loudly(tmp_path):
    env_file = tmp_path / "env"
    env_file.write_text("")

    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", str(env_file),
         "config"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )

    assert result.returncode != 0
    # Which required var's interpolation error surfaces first is
    # unspecified - confirmed non-deterministic across repeated runs
    # (compose doesn't guarantee a stable service/variable iteration
    # order), so assert the generic "point at .env" shape every one of
    # docker-compose.yml's `:?set X in .env` required-var errors shares,
    # not one specific variable name.
    assert "in .env" in result.stderr
