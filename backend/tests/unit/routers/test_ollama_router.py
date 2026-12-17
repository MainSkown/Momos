"""ollama_router.py - see docs/testing-crawler-reports/routers.md's
ollama_router.py section. Fixed gap: download_model raising
ModelAlreadyDownloadingException (already-queued/downloading) or
ModelAlreadyDownloadedException (already-downloaded) now both map to
409, instead of falling through to the router's generic 500."""

import importlib
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from main import app
from src.schemas import LocalWeightsEntry, LocalWeightsList
from src.utils.exceptions import (
    InvalidModelNameException,
    InvalidWeightsFileException,
    ModelAlreadyDownloadedException,
    ModelAlreadyDownloadingException,
    WeightsFileNotFoundException,
)

ollama_router = importlib.import_module("src.routers.ollama_router")

MODEL_NAME = "llama3:8b"


def model_data(**overrides):
    body = {
        "family": "llama",
        "name": MODEL_NAME,
        "parameters_size_b": 8.0,
        "thinking": False,
        "context_window": 8192,
        "size_gb": 4.5,
    }
    body.update(overrides)
    return body


def test_get_models_list_happy_path(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "get_models_list",
        AsyncMock(return_value={"models": [model_data()]}),
    )
    response = api_client.get("/api/ollama/models")
    assert response.status_code == 200
    assert response.json()["models"][0]["name"] == MODEL_NAME


def test_get_models_list_error_returns_500(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "get_models_list",
        AsyncMock(side_effect=RuntimeError("ollama unreachable")),
    )
    response = api_client.get("/api/ollama/models")
    assert response.status_code == 500


def test_post_model_happy_path_returns_202(api_client, monkeypatch):
    mock_download = AsyncMock(return_value=MODEL_NAME)
    monkeypatch.setattr(ollama_router.OllamaService, "download_model", mock_download)
    response = api_client.post("/api/ollama/model", json={"model_name": MODEL_NAME})
    assert response.status_code == 202
    assert response.json() == {
        "status": "pending",
        "message": f"Download initiated for {MODEL_NAME}",
        "model_name": MODEL_NAME,
    }
    mock_download.assert_called_once_with(MODEL_NAME)


def test_post_model_echoes_normalized_name_not_the_typed_one(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService, "download_model", AsyncMock(return_value="llama3:latest")
    )
    response = api_client.post("/api/ollama/model", json={"model_name": "llama3"})
    assert response.status_code == 202
    assert response.json() == {
        "status": "pending",
        "message": "Download initiated for llama3:latest",
        "model_name": "llama3:latest",
    }


def test_post_model_already_queued_returns_409(api_client, monkeypatch):
    """Fixed (routers.md confirmed gap): already-queued/downloading now
    raises ModelAlreadyDownloadingException, mapped to 409."""
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "download_model",
        AsyncMock(
            side_effect=ollama_router.ModelAlreadyDownloadingException(
                f"{MODEL_NAME} is already queued", MODEL_NAME
            )
        ),
    )
    response = api_client.post("/api/ollama/model", json={"model_name": MODEL_NAME})
    assert response.status_code == 409


def test_post_model_already_downloaded_returns_409(api_client, monkeypatch):
    """Fixed (routers.md confirmed gap): already-downloaded now raises
    ModelAlreadyDownloadedException, mapped to 409."""
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "download_model",
        AsyncMock(
            side_effect=ollama_router.ModelAlreadyDownloadedException(
                f"{MODEL_NAME} is already downloaded", MODEL_NAME
            )
        ),
    )
    response = api_client.post("/api/ollama/model", json={"model_name": MODEL_NAME})
    assert response.status_code == 409


def test_delete_model_happy_path(api_client, monkeypatch):
    mock_delete = AsyncMock(return_value=None)
    monkeypatch.setattr(ollama_router.OllamaService, "delete_model", mock_delete)
    response = api_client.request(
        "DELETE", "/api/ollama/model", json={"model_name": MODEL_NAME}
    )
    assert response.status_code == 200
    mock_delete.assert_called_once_with(MODEL_NAME)


def test_delete_model_error_returns_500(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "delete_model",
        AsyncMock(side_effect=RuntimeError("ollama delete failed")),
    )
    response = api_client.request(
        "DELETE", "/api/ollama/model", json={"model_name": MODEL_NAME}
    )
    assert response.status_code == 500


def test_get_downloadable_models_happy_path(api_client):
    # api_client's fixture already sets app.state.ollama_models = [] -
    # mirroring what main.py's real (skipped-in-tests) lifespan would.
    response = api_client.get("/api/ollama/downloadable_models")
    assert response.status_code == 200
    assert response.json() == {"models": []}


def test_get_downloadable_models_without_lifespan_state_is_unhandled_500():
    """Testability blocker confirmed (routers.md): the route reads
    request.app.state.ollama_models with no try/except of its own and no
    default - skip the real lifespan (as every router-unit test here
    does) without setting the state by hand, and this isn't a clean
    HTTPException(500) at all, it's an unhandled AttributeError that
    Starlette's own default error handler turns into a bare 500."""
    # main.app is a process-wide singleton (every test imports the SAME
    # object) - another test's api_client fixture may have already set
    # app.state.ollama_models, so that has to be undone here rather than
    # relied on to simply never have happened.
    if hasattr(app.state, "ollama_models"):
        del app.state.ollama_models
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/ollama/downloadable_models")
    assert response.status_code == 500
    assert response.headers["content-type"] != "application/json"


def test_get_download_queue_details_shape(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "get_download_queue",
        MagicMock(return_value={"current": MODEL_NAME, "queue": ["other-model"]}),
    )
    response = api_client.get("/api/ollama/download_queue")
    assert response.status_code == 200
    assert response.json() == {"current": MODEL_NAME, "queue": ["other-model"]}


def test_post_model_invalid_name_returns_422(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "download_model",
        AsyncMock(side_effect=InvalidModelNameException("Model name ':bad' is invalid")),
    )
    response = api_client.post("/api/ollama/model", json={"model_name": ":bad"})
    assert response.status_code == 422
    assert "Model name ':bad' is invalid" in response.json()["detail"]


def test_import_model_happy_path_returns_202(api_client, monkeypatch):
    mock_import = AsyncMock(return_value=MODEL_NAME)
    monkeypatch.setattr(ollama_router.OllamaService, "import_model", mock_import)
    response = api_client.post(
        "/api/ollama/model/import",
        json={"model_name": MODEL_NAME, "weights_file": "my.gguf"},
    )
    assert response.status_code == 202
    assert response.json() == {
        "status": "pending",
        "message": f"Import initiated for {MODEL_NAME}",
        "model_name": MODEL_NAME,
    }
    mock_import.assert_called_once_with(MODEL_NAME, "my.gguf")


def test_import_model_echoes_normalized_name_not_the_typed_one(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService, "import_model", AsyncMock(return_value="mymodel:latest")
    )
    response = api_client.post(
        "/api/ollama/model/import",
        json={"model_name": "mymodel", "weights_file": "my.gguf"},
    )
    assert response.status_code == 202
    assert response.json() == {
        "status": "pending",
        "message": "Import initiated for mymodel:latest",
        "model_name": "mymodel:latest",
    }


@pytest.mark.parametrize(
    ("error", "status_code", "detail_fragment"),
    [
        pytest.param(
            InvalidModelNameException("Model name ':bad' is invalid"),
            422,
            "Model name ':bad' is invalid",
            id="invalid-model-name-422",
        ),
        pytest.param(
            InvalidWeightsFileException("Weights filename must end with .gguf"),
            400,
            "Weights filename must end with .gguf",
            id="invalid-weights-file-400",
        ),
        pytest.param(
            WeightsFileNotFoundException("Weights file not found: my.gguf"),
            404,
            "Weights file not found: my.gguf",
            id="weights-file-missing-404",
        ),
        pytest.param(
            ModelAlreadyDownloadingException("Model 'x' is already downloading or queued.", MODEL_NAME),
            409,
            "already downloading or queued",
            id="already-queued-409",
        ),
        pytest.param(
            ModelAlreadyDownloadedException("Model x already downloaded", MODEL_NAME),
            409,
            "already downloaded",
            id="already-downloaded-409",
        ),
    ],
)
def test_import_model_domain_errors_map_to_status(
    api_client, monkeypatch, error, status_code, detail_fragment
):
    monkeypatch.setattr(
        ollama_router.OllamaService, "import_model", AsyncMock(side_effect=error)
    )
    response = api_client.post(
        "/api/ollama/model/import",
        json={"model_name": MODEL_NAME, "weights_file": "my.gguf"},
    )
    assert response.status_code == status_code
    assert detail_fragment in response.json()["detail"]


def test_import_model_unexpected_error_returns_generic_500(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "import_model",
        AsyncMock(side_effect=RuntimeError("secret internal failure")),
    )
    response = api_client.post(
        "/api/ollama/model/import",
        json={"model_name": MODEL_NAME, "weights_file": "my.gguf"},
    )
    assert response.status_code == 500
    assert "secret internal failure" not in response.json()["detail"]


def test_import_model_body_without_weights_file_returns_422(api_client, monkeypatch):
    mock_import = AsyncMock(return_value=None)
    monkeypatch.setattr(ollama_router.OllamaService, "import_model", mock_import)
    response = api_client.post("/api/ollama/model/import", json={"model_name": MODEL_NAME})
    assert response.status_code == 422
    mock_import.assert_not_called()


def test_get_local_weights_happy_path(api_client, monkeypatch):
    listing = LocalWeightsList(
        directory="/data/models",
        files=[LocalWeightsEntry(filename="my.gguf", size_gb=1.5)],
    )
    monkeypatch.setattr(
        ollama_router.OllamaService, "get_local_weights", MagicMock(return_value=listing)
    )
    response = api_client.get("/api/ollama/local_weights")
    assert response.status_code == 200
    assert response.json() == {
        "directory": "/data/models",
        "files": [{"filename": "my.gguf", "size_gb": 1.5}],
    }


def test_get_local_weights_unexpected_error_returns_500(api_client, monkeypatch):
    monkeypatch.setattr(
        ollama_router.OllamaService,
        "get_local_weights",
        MagicMock(side_effect=RuntimeError("disk on fire")),
    )
    response = api_client.get("/api/ollama/local_weights")
    assert response.status_code == 500
    assert "disk on fire" not in response.json()["detail"]
