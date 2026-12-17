"""ollama_manager.py - see docs/testing-crawler-reports/core-config-ollama-misc.md.
Uses the conftest fake_ollama_client fixture (patches the ollama_manager
singleton's .client attribute) so the real OllamaManager/capabilities_from_show_info
code runs unmodified against a scripted AsyncClient."""

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import ollama
import pytest
import sqlalchemy

from src.core import settings as live_settings
from src.core.config import Settings
from src.core.ollama_manager import OllamaManager, capabilities_from_show_info, ollama_manager

# src.core's own __init__ does `from .ollama_manager import ollama_manager`,
# which rebinds the package attribute `src.core.ollama_manager` to the
# singleton INSTANCE, shadowing the submodule of the same name - so any
# attribute-path monkeypatch target string/`import ... as x` resolves to
# the instance, not the module. Pull the real module straight out of
# sys.modules instead (it's already loaded, imported above).
ollama_manager_module = sys.modules["src.core.ollama_manager"]


def _settings(**overrides):
    defaults = dict(
        POSTGRES_USER="user",
        POSTGRES_PASSWORD="password",
        POSTGRES_DB="db",
        POSTGRES_HOST="localhost",
        OLLAMA_HOST="ollama",
        OLLAMA_PORT=11434,
    )
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


# --- config.py: database_url credential encoding (Phase 4 item 2) --------
# Lives here rather than a dedicated test_config.py because the task's own
# layout/verification command only runs test_ollama_manager.py and
# test_ollama_service.py, and the crawler report that surfaced this bug
# (core-config-ollama-misc.md) covers config.py together with
# ollama_manager.py as one area.


def test_database_url_percent_encodes_special_characters_and_round_trips():
    """A Postgres password containing '@' must survive intact through
    sqlalchemy.engine.make_url (what DatabaseManager's create_engine parses
    the URL with internally), which splits userinfo from host on the FIRST
    unencoded '@' it finds. Without percent-encoding the password, that
    split lands in the wrong place: the password gets truncated and the
    host gains the rest of the password as a prefix - a real connection
    would then fail to authenticate (or worse, resolve a wrong host) with
    no indication the original password was ever different."""
    settings = _settings(POSTGRES_PASSWORD="p@ssword")

    assert settings.database_url == "postgresql://user:p%40ssword@localhost:5432/db"

    parsed = sqlalchemy.engine.make_url(settings.database_url)

    assert parsed.password == "p@ssword"
    assert parsed.host == "localhost"


def test_database_url_round_trips_a_plain_password():
    """Sanity check / contrast case: without a special character, the same
    construction DOES parse correctly - isolating the bug to the encoding
    gap, not to database_url's basic shape."""
    settings = _settings(POSTGRES_PASSWORD="plainpassword")

    url = sqlalchemy.engine.make_url(settings.database_url)

    assert url.username == "user"
    assert url.password == "plainpassword"
    assert url.host == "localhost"
    assert url.port == 5432
    assert url.database == "db"


# --- capabilities_from_show_info: context-window detection ---------------


def test_context_window_read_from_real_show_response():
    """Pins the .modelinfo/model_info alias contract: a real ollama.ShowResponse
    is constructed with the library's own alias kwarg (model_info=...), and the
    code must read it back via the real attribute name (.modelinfo), not the
    alias. If a future ollama version renames the attribute, this breaks."""
    show_info = ollama.ShowResponse(model_info={"llama.context_length": 32768})

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["context_window"] == 32768


def test_context_window_falls_back_to_2048_when_key_missing():
    show_info = ollama.ShowResponse(model_info={"some.other_key": 99})

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["context_window"] == 2048


def test_context_window_requires_exact_context_length_suffix():
    """A key that merely contains "context_length" without the leading dot
    (or as a prefix of a longer suffix) must not match - only an exact
    "*.context_length" suffix should."""
    show_info = ollama.ShowResponse(
        model_info={"llama.context_length_hint": 16384, "context_length": 8192}
    )

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["context_window"] == 2048


def test_context_window_coerces_string_value_to_int():
    show_info = ollama.ShowResponse(model_info={"llama.context_length": "32768"})

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["context_window"] == 32768
    assert isinstance(result["context_window"], int)


# --- capabilities_from_show_info: thinking detection ----------------------


def test_thinking_true_when_capability_present():
    show_info = ollama.ShowResponse(model_info={}, capabilities=["completion", "thinking"])

    result = capabilities_from_show_info("some-model", show_info)

    assert result["thinking"] is True


def test_thinking_false_when_capability_absent_and_name_has_no_hit():
    show_info = ollama.ShowResponse(model_info={}, capabilities=["completion"])

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["thinking"] is False


def test_thinking_true_from_name_fallback_case_insensitive():
    show_info = ollama.ShowResponse(model_info={})

    result = capabilities_from_show_info("DeepSeek-R1-Distill", show_info)

    assert result["thinking"] is True


def test_thinking_handles_missing_capabilities_without_error():
    show_info = ollama.ShowResponse(model_info={}, capabilities=None)

    result = capabilities_from_show_info("llama3:8b", show_info)

    assert result["thinking"] is False


# --- OllamaManager.list_models / show / delete_model: error wrapping -----


@pytest.mark.asyncio
async def test_list_models_wraps_client_exception_in_runtime_error(
    fake_ollama_client,
):
    fake_ollama_client.list.side_effect = ConnectionError("ollama is down")

    with pytest.raises(RuntimeError, match="ollama is down"):
        await ollama_manager.list_models()


@pytest.mark.asyncio
async def test_list_models_does_not_swallow_cancelled_error(fake_ollama_client):
    """asyncio.CancelledError is a BaseException, not an Exception - the
    bare `except Exception` in list_models must let it propagate unwrapped."""
    fake_ollama_client.list.side_effect = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await ollama_manager.list_models()


@pytest.mark.asyncio
async def test_delete_model_names_the_model_in_the_error(fake_ollama_client):
    fake_ollama_client.delete.side_effect = Exception("boom")

    with pytest.raises(RuntimeError, match="llama3:8b"):
        await ollama_manager.delete_model("llama3:8b")


@pytest.mark.asyncio
async def test_show_wraps_client_exception_in_runtime_error(fake_ollama_client):
    fake_ollama_client.show.side_effect = Exception("not found")

    with pytest.raises(RuntimeError, match="llama3:8b"):
        await ollama_manager.show("llama3:8b")


@pytest.mark.asyncio
async def test_get_model_capabilities_delegates_to_pure_function(fake_ollama_client):
    fake_ollama_client.show.return_value = ollama.ShowResponse(
        model_info={"llama.context_length": 4096}, capabilities=["thinking"]
    )

    result = await ollama_manager.get_model_capabilities("llama3:8b")

    fake_ollama_client.show.assert_awaited_once_with("llama3:8b")
    assert result == {"thinking": True, "context_window": 4096}


# --- OllamaManager.pull_model: async generator ----------------------------


async def _fake_progress_stream(items):
    for item in items:
        yield item


@pytest.mark.asyncio
async def test_pull_model_yields_progress_with_model_name_set(fake_ollama_client):
    fake_ollama_client.pull.return_value = _fake_progress_stream(
        [ollama.ProgressResponse(status="downloading", completed=10, total=100)]
    )

    results = [item async for item in ollama_manager.pull_model("llama3:8b")]

    assert len(results) == 1
    assert results[0].model == "llama3:8b"
    assert results[0].status == "downloading"
    assert results[0].completed == 10
    assert results[0].total == 100


@pytest.mark.asyncio
async def test_pull_model_status_none_becomes_empty_string(fake_ollama_client):
    fake_ollama_client.pull.return_value = _fake_progress_stream(
        [ollama.ProgressResponse(status=None, completed=None, total=None)]
    )

    results = [item async for item in ollama_manager.pull_model("llama3:8b")]

    assert results[0].status == ""


@pytest.mark.asyncio
async def test_pull_model_mid_stream_failure_still_yields_earlier_items_then_raises(
    fake_ollama_client,
):
    async def failing_stream():
        yield ollama.ProgressResponse(status="downloading", completed=1, total=100)
        yield ollama.ProgressResponse(status="downloading", completed=2, total=100)
        raise ConnectionError("connection dropped")

    fake_ollama_client.pull.return_value = failing_stream()

    collected = []
    with pytest.raises(RuntimeError, match="llama3:8b"):
        async for item in ollama_manager.pull_model("llama3:8b"):
            collected.append(item)

    assert len(collected) == 2
    assert [c.completed for c in collected] == [1, 2]


# --- OllamaManager.import_weights: async generator ------------------------


@pytest.mark.asyncio
async def test_import_weights_uploads_blob_then_creates_model_from_its_digest(
    fake_ollama_client,
):
    weights_path = Path("/models/w.gguf")
    fake_ollama_client.create_blob.return_value = "sha256:abc"
    fake_ollama_client.create.return_value = _fake_progress_stream(
        [
            ollama.ProgressResponse(status="creating", completed=1, total=2),
            ollama.ProgressResponse(status="success"),
        ]
    )

    results = [
        item
        async for item in ollama_manager.import_weights("my-model:latest", weights_path)
    ]

    assert [(r.model, r.status, r.completed, r.total) for r in results] == [
        ("my-model:latest", "uploading weights", None, None),
        ("my-model:latest", "creating", 1, 2),
        ("my-model:latest", "success", None, None),
    ]
    fake_ollama_client.create_blob.assert_awaited_once_with(weights_path)
    fake_ollama_client.create.assert_awaited_once_with(
        "my-model:latest", files={"w.gguf": "sha256:abc"}, stream=True
    )


@pytest.mark.asyncio
async def test_import_weights_create_blob_failure_raises_after_upload_notice_without_creating(
    fake_ollama_client,
):
    fake_ollama_client.create_blob.side_effect = ConnectionError("upload failed")

    collected = []
    with pytest.raises(RuntimeError, match="my-model:latest"):
        async for item in ollama_manager.import_weights(
            "my-model:latest", Path("/models/w.gguf")
        ):
            collected.append(item)

    assert [c.status for c in collected] == ["uploading weights"]
    fake_ollama_client.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_import_weights_mid_stream_failure_keeps_earlier_items_then_raises(
    fake_ollama_client,
):
    async def failing_stream():
        yield ollama.ProgressResponse(status="creating", completed=1, total=2)
        raise ConnectionError("connection dropped")

    fake_ollama_client.create_blob.return_value = "sha256:abc"
    fake_ollama_client.create.return_value = failing_stream()

    collected = []
    with pytest.raises(RuntimeError, match="my-model:latest"):
        async for item in ollama_manager.import_weights(
            "my-model:latest", Path("/models/w.gguf")
        ):
            collected.append(item)

    assert [(c.status, c.completed) for c in collected] == [
        ("uploading weights", None),
        ("creating", 1),
    ]


@pytest.mark.asyncio
async def test_import_weights_status_none_becomes_empty_string(fake_ollama_client):
    fake_ollama_client.create_blob.return_value = "sha256:abc"
    fake_ollama_client.create.return_value = _fake_progress_stream(
        [ollama.ProgressResponse(status=None, completed=None, total=None)]
    )

    results = [
        item
        async for item in ollama_manager.import_weights(
            "my-model:latest", Path("/models/w.gguf")
        )
    ]

    assert results[-1].status == ""


# --- OllamaManager.reconfigure: resolved-connection source of truth ------
# Milestone 3 (remote Ollama connection), O4. Tests build a fresh
# OllamaManager() instance rather than mutating the module-level
# `ollama_manager` singleton, so they never leak state into other tests
# in this file/suite.


def test_init_seeds_base_url_from_settings_and_empty_headers():
    manager = OllamaManager()

    assert manager.base_url == live_settings.ollama_url
    assert manager.headers == {}


async def test_reconfigure_updates_base_url_and_headers_attributes():
    manager = OllamaManager()

    await manager.reconfigure(
        "http://remote-host:9999", headers={"Authorization": "Bearer secret"}, timeout=42.0
    )

    assert manager.base_url == "http://remote-host:9999"
    assert manager.headers == {"Authorization": "Bearer secret"}


async def test_reconfigure_rebuilds_client_so_subsequent_calls_use_new_host_and_headers():
    manager = OllamaManager()

    await manager.reconfigure(
        "http://remote-host:9999", headers={"Authorization": "Bearer secret"}, timeout=42.0
    )

    assert str(manager.client._client.base_url) == "http://remote-host:9999"
    assert dict(manager.client._client.headers)["authorization"] == "Bearer secret"
    assert manager.client._client.timeout == httpx.Timeout(42.0)


async def test_reconfigure_without_headers_defaults_to_empty_dict():
    manager = OllamaManager()

    await manager.reconfigure("http://remote-host:9999")

    assert manager.headers == {}


async def test_reconfigure_with_timeout_none_preserves_existing_default():
    manager = OllamaManager()
    default_timeout = manager.client._client.timeout

    await manager.reconfigure("http://remote-host:9999", headers={"Authorization": "Bearer x"})

    assert manager.client._client.timeout == default_timeout


async def test_reconfigure_closes_the_previous_client_when_called_again(monkeypatch):
    """Q1 (Milestone 3 code review): reconfigure() must await the old
    client's close() (ollama.AsyncClient's own async close method, which
    internally awaits the wrapped httpx client's aclose()) rather than just
    dropping the reference, otherwise every Local<->Remote toggle leaks the
    previous AsyncClient's connection pool. Verified red->green: before
    this fix, reconfigure() only ever did `self.client = AsyncClient(...)`,
    and this test failed with AttributeError (reconfigure wasn't even
    async yet) and then, once made async, with close() never invoked."""
    created_clients = []

    def fake_async_client(*args, **kwargs):
        client = MagicMock()
        client.close = AsyncMock()
        created_clients.append(client)
        return client

    monkeypatch.setattr(ollama_manager_module, "AsyncClient", fake_async_client)
    manager = OllamaManager()

    await manager.reconfigure("http://host-a:1111")
    first_client = created_clients[-1]

    await manager.reconfigure("http://host-b:2222")

    first_client.close.assert_awaited_once()
    assert manager.client is created_clients[-1]
    assert manager.client is not first_client
