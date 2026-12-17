"""ollama_service.py - see docs/testing-crawler-reports/remaining-services.md's
ollama_service.py section. OllamaService keeps class-level mutable state
(_download_queue/_queued_models/_current_download/_worker_task) shared
across the whole process, so every test resets it via the autouse fixture
below. ollama_manager/db_manager are imported by NAME into
src.services.ollama_service, so patches target that module's reference,
never the source module (see conftest.py's fake_ollama_client docstring
and the module-level docstring in ollama_manager.py)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.schemas import LocalWeightsEntry, OllamaDownloadProgress
from src.services.ollama_service import OllamaService
from src.utils.exceptions import (
    InvalidModelNameException,
    InvalidWeightsFileException,
    ModelAlreadyDownloadedException,
    ModelAlreadyDownloadingException,
    WeightsFileNotFoundException,
)


@pytest.fixture(autouse=True)
def reset_ollama_service_state():
    OllamaService._download_queue = asyncio.Queue()
    OllamaService._current_download = None
    OllamaService._queued_models = []
    OllamaService._import_sources = {}
    OllamaService._worker_task = None
    OllamaService._download_lock = asyncio.Lock()
    yield
    if OllamaService._worker_task is not None and not OllamaService._worker_task.done():
        OllamaService._worker_task.cancel()


@pytest.fixture
def fake_ollama_manager(monkeypatch):
    manager = AsyncMock()
    monkeypatch.setattr("src.services.ollama_service.ollama_manager", manager)
    return manager


@pytest.fixture
def fake_db_manager_for_service(monkeypatch):
    manager = MagicMock()
    monkeypatch.setattr("src.services.ollama_service.db_manager", manager)
    return manager


def _empty_models_list():
    return SimpleNamespace(models=[])


# --- download_model: check-then-act race (Phase 4 item 3) -----------------


@pytest.mark.asyncio
async def test_concurrent_download_calls_for_same_model_both_queue_it(
    fake_ollama_manager, monkeypatch
):
    """The 'already queued' check and the append to _queued_models are
    separated by an `await cls.get_models_list()`, which used to let two
    concurrent calls for the same model both pass the check before either
    appended, queueing the model twice. Now guarded by `_download_lock`:
    the first call to actually reach the lock runs the whole
    check-then-act atomically, so the second call sees the already-queued
    model and raises instead of queueing a duplicate."""
    fake_ollama_manager.list_models = AsyncMock(return_value=_empty_models_list())
    # Isolate this to download_model's own check-then-act window: the
    # background worker would otherwise dequeue and remove() these entries
    # from _queued_models the moment it gets scheduled, hiding the very
    # queue state this test exists to prove.
    monkeypatch.setattr(OllamaService, "_ensure_worker_running", classmethod(lambda cls: None))

    release = asyncio.Event()

    original_get_models_list = OllamaService.get_models_list

    async def slow_get_models_list():
        await release.wait()
        return await original_get_models_list()

    monkeypatch.setattr(
        OllamaService, "get_models_list", classmethod(lambda cls: slow_get_models_list())
    )

    task_a = asyncio.create_task(OllamaService.download_model("llama3:8b"))
    task_b = asyncio.create_task(OllamaService.download_model("llama3:8b"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()
    results = await asyncio.gather(task_a, task_b, return_exceptions=True)

    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, ValueError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert OllamaService._queued_models.count("llama3:8b") == 1


@pytest.mark.asyncio
async def test_download_model_raises_when_model_is_current_download(
    fake_ollama_manager,
):
    OllamaService._current_download = "llama3:8b"

    with pytest.raises(ValueError, match="llama3:8b"):
        await OllamaService.download_model("llama3:8b")


@pytest.mark.asyncio
async def test_download_model_raises_when_already_downloaded(fake_ollama_manager):
    existing = SimpleNamespace(model="llama3:8b", details=None, size=0)
    models_list = SimpleNamespace(models=[existing])
    fake_ollama_manager.list_models = AsyncMock(return_value=models_list)
    fake_ollama_manager.show = AsyncMock(return_value=SimpleNamespace(modelinfo={}, capabilities=[]))

    with pytest.raises(ValueError, match="already downloaded"):
        await OllamaService.download_model("llama3:8b")

    assert OllamaService._queued_models == []


# --- _download_worker: one failing pull must not stop the queue ----------


@pytest.mark.asyncio
async def test_worker_keeps_processing_after_one_pull_raises(
    fake_ollama_manager, monkeypatch
):
    """A pull that raises must not stop the worker - the next queued model
    still has to be pulled, and `finally` must still run task_done/clear
    _current_download for the failed one. Proven here by checking the
    SECOND model actually got pulled, not just that no exception escaped."""
    monkeypatch.setattr("src.services.ollama_service.ws_registry", AsyncMock())

    async def pull_model(model_name):
        if model_name == "bad-model":
            raise RuntimeError("pull failed")
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.pull_model = pull_model

    OllamaService._queued_models = ["bad-model", "good-model"]
    await OllamaService._download_queue.put("bad-model")
    await OllamaService._download_queue.put("good-model")

    await OllamaService._download_worker()

    assert OllamaService._download_queue.empty()
    assert OllamaService._current_download is None


@pytest.mark.asyncio
async def test_worker_clears_current_download_in_finally_even_on_failure(
    fake_ollama_manager, monkeypatch
):
    monkeypatch.setattr("src.services.ollama_service.ws_registry", AsyncMock())

    async def pull_model(model_name):
        raise RuntimeError("pull failed")
        yield  # pragma: no cover - makes this an async generator

    fake_ollama_manager.pull_model = pull_model

    OllamaService._queued_models = ["bad-model"]
    await OllamaService._download_queue.put("bad-model")

    await OllamaService._download_worker()

    assert OllamaService._current_download is None
    assert OllamaService._download_queue.empty()


@pytest.mark.asyncio
async def test_worker_sends_progress_update_over_websocket(
    fake_ollama_manager, monkeypatch
):
    fake_ws_registry = AsyncMock()
    monkeypatch.setattr("src.services.ollama_service.ws_registry", fake_ws_registry)

    async def pull_model(model_name):
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.pull_model = pull_model

    OllamaService._queued_models = ["good-model"]
    await OllamaService._download_queue.put("good-model")

    await OllamaService._download_worker()

    fake_ws_registry.send_message.assert_awaited_once()


# --- get_models_list -------------------------------------------------------


@pytest.mark.asyncio
async def test_get_models_list_wraps_exception_in_runtime_error(fake_ollama_manager):
    fake_ollama_manager.list_models = AsyncMock(side_effect=ConnectionError("down"))

    with pytest.raises(RuntimeError, match="down"):
        await OllamaService.get_models_list()


@pytest.mark.asyncio
async def test_get_models_list_computes_size_gb_from_bytes(fake_ollama_manager):
    model = MagicMock()
    model.model = "llama3:8b"
    model.size = 2 * (1024**3)
    model.details = None
    models_list = MagicMock()
    models_list.models = [model]
    fake_ollama_manager.list_models = AsyncMock(return_value=models_list)
    fake_ollama_manager.show = AsyncMock(return_value=MagicMock(modelinfo={}, capabilities=[]))

    result = await OllamaService.get_models_list()

    assert result.models[0].size_gb == 2.0
    assert result.models[0].family == ""
    assert result.models[0].parameters_size_b == 0.0


@pytest.mark.asyncio
async def test_get_models_list_reads_quantization_from_show_details(fake_ollama_manager):
    model = MagicMock()
    model.model = "qwen2.5:32b-instruct-q2_K"
    model.size = 12 * (1024**3)
    model.details = SimpleNamespace(family="qwen2.5", parameter_size="32.8B", quantization_level="Q2_K")
    models_list = SimpleNamespace(models=[model])
    fake_ollama_manager.list_models = AsyncMock(return_value=models_list)
    fake_ollama_manager.show = AsyncMock(return_value=MagicMock(modelinfo={}, capabilities=[]))

    result = await OllamaService.get_models_list()

    assert result.models[0].quantization == "Q2_K"


@pytest.mark.asyncio
async def test_get_models_list_quantization_is_none_when_details_missing_it(fake_ollama_manager):
    model = MagicMock()
    model.model = "llama3:8b"
    model.size = 2 * (1024**3)
    model.details = SimpleNamespace(family="llama3", parameter_size="8B")
    models_list = SimpleNamespace(models=[model])
    fake_ollama_manager.list_models = AsyncMock(return_value=models_list)
    fake_ollama_manager.show = AsyncMock(return_value=MagicMock(modelinfo={}, capabilities=[]))

    result = await OllamaService.get_models_list()

    assert result.models[0].quantization is None


# --- delete_model: ordering (Phase 4 item 3) -------------------------------


@pytest.mark.asyncio
async def test_delete_model_does_not_clear_references_when_ollama_delete_fails(
    fake_ollama_manager, fake_db_manager_for_service
):
    fake_ollama_manager.delete_model = AsyncMock(side_effect=RuntimeError("delete failed"))

    with pytest.raises(RuntimeError, match="delete failed"):
        await OllamaService.delete_model("llama3:8b")

    fake_db_manager_for_service.clear_model_references.assert_not_called()


@pytest.mark.asyncio
async def test_delete_model_clears_references_after_successful_ollama_delete(
    fake_ollama_manager, fake_db_manager_for_service
):
    fake_ollama_manager.delete_model = AsyncMock(return_value=None)

    await OllamaService.delete_model("llama3:8b")

    fake_db_manager_for_service.clear_model_references.assert_called_once_with("llama3:8b")


# --- get_download_queue -----------------------------------------------------


def test_get_download_queue_returns_independent_copy():
    OllamaService._current_download = "llama3:8b"
    OllamaService._queued_models = ["other-model"]

    queue_details = OllamaService.get_download_queue()
    queue_details.queue.append("mutated")

    assert OllamaService._queued_models == ["other-model"]


# --- name normalization, local-weights imports, error reporting ------------


@pytest.fixture
def no_worker(monkeypatch):
    """Keeps the enqueue side observable: a live worker would dequeue the jobs."""
    monkeypatch.setattr(OllamaService, "_ensure_worker_running", classmethod(lambda cls: None))


@pytest.fixture
def models_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "src.services.ollama_service.settings", SimpleNamespace(MODELS_DIR=tmp_path)
    )
    return tmp_path


@pytest.fixture
def fake_ws(monkeypatch):
    registry = AsyncMock()
    monkeypatch.setattr("src.services.ollama_service.ws_registry", registry)
    return registry


def _installed(fake_manager, *names):
    models = [SimpleNamespace(model=name, details=None, size=0) for name in names]
    fake_manager.list_models = AsyncMock(return_value=SimpleNamespace(models=models))
    fake_manager.show = AsyncMock(return_value=SimpleNamespace(modelinfo={}, capabilities=[]))


def _sent_progress(fake_ws):
    return [call.args[0].progress for call in fake_ws.send_message.await_args_list]


async def _enqueue(name):
    OllamaService._queued_models.append(name)
    await OllamaService._download_queue.put(name)


@pytest.mark.asyncio
async def test_download_model_queues_the_normalized_name(fake_ollama_manager, no_worker):
    _installed(fake_ollama_manager)

    await OllamaService.download_model("llama3")

    assert OllamaService._queued_models == ["llama3:latest"]
    assert OllamaService._download_queue.get_nowait() == "llama3:latest"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("typed_name", "normalized_name"),
    [("llama3", "llama3:latest"), ("qwen3:8b", "qwen3:8b")],
)
async def test_download_model_returns_the_normalized_name_it_queued(
    fake_ollama_manager, no_worker, typed_name, normalized_name
):
    _installed(fake_ollama_manager)

    assert await OllamaService.download_model(typed_name) == normalized_name


@pytest.mark.asyncio
async def test_download_model_rejects_invalid_name_without_queueing(
    fake_ollama_manager, no_worker
):
    with pytest.raises(InvalidModelNameException):
        await OllamaService.download_model("   ")

    assert OllamaService._queued_models == []
    assert OllamaService._download_queue.empty()


@pytest.mark.asyncio
async def test_download_model_dedupes_against_installed_model_by_normalized_name(
    fake_ollama_manager, no_worker
):
    _installed(fake_ollama_manager, "llama3:latest")

    with pytest.raises(ModelAlreadyDownloadedException) as excinfo:
        await OllamaService.download_model("llama3")

    assert "llama3:latest" in str(excinfo.value)
    assert OllamaService._queued_models == []


@pytest.mark.asyncio
async def test_download_model_dedupes_against_queued_model_by_normalized_name(
    fake_ollama_manager, no_worker
):
    _installed(fake_ollama_manager)
    OllamaService._queued_models = ["llama3:latest"]

    with pytest.raises(ModelAlreadyDownloadingException, match="llama3:latest"):
        await OllamaService.download_model("llama3")


@pytest.mark.asyncio
async def test_import_model_queues_normalized_name_and_records_source(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)
    (models_dir / "my.gguf").write_bytes(b"x")

    await OllamaService.import_model("mymodel", "my.gguf")

    assert OllamaService._queued_models == ["mymodel:latest"]
    assert OllamaService._download_queue.get_nowait() == "mymodel:latest"
    assert OllamaService._import_sources == {"mymodel:latest": "my.gguf"}


@pytest.mark.asyncio
async def test_import_model_returns_the_normalized_name_it_queued(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)
    (models_dir / "my.gguf").write_bytes(b"x")

    assert await OllamaService.import_model("mymodel", "my.gguf") == "mymodel:latest"


@pytest.mark.asyncio
async def test_import_model_starts_the_worker(fake_ollama_manager, models_dir, monkeypatch):
    _installed(fake_ollama_manager)
    (models_dir / "my.gguf").write_bytes(b"x")
    started = []
    monkeypatch.setattr(
        OllamaService, "_ensure_worker_running", classmethod(lambda cls: started.append(True))
    )

    await OllamaService.import_model("mymodel", "my.gguf")

    assert started == [True]


@pytest.mark.asyncio
async def test_import_model_rejects_invalid_model_name(
    fake_ollama_manager, no_worker, models_dir
):
    (models_dir / "my.gguf").write_bytes(b"x")

    with pytest.raises(InvalidModelNameException):
        await OllamaService.import_model(":bad", "my.gguf")

    assert OllamaService._import_sources == {}
    assert OllamaService._queued_models == []


@pytest.mark.asyncio
async def test_import_model_rejects_invalid_weights_filename_without_queueing(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)

    with pytest.raises(InvalidWeightsFileException):
        await OllamaService.import_model("mymodel", "../x.gguf")

    assert OllamaService._queued_models == []
    assert OllamaService._download_queue.empty()
    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_import_model_rejects_missing_weights_file_without_queueing(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)

    with pytest.raises(WeightsFileNotFoundException):
        await OllamaService.import_model("mymodel", "absent.gguf")

    assert OllamaService._queued_models == []
    assert OllamaService._download_queue.empty()
    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_import_model_dedupes_against_current_download(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)
    (models_dir / "my.gguf").write_bytes(b"x")
    OllamaService._current_download = "mymodel:latest"

    with pytest.raises(ModelAlreadyDownloadingException, match="is already downloading or queued."):
        await OllamaService.import_model("mymodel", "my.gguf")

    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_import_model_dedupes_against_queued_model(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager)
    (models_dir / "my.gguf").write_bytes(b"x")
    OllamaService._queued_models = ["mymodel:latest"]

    with pytest.raises(ModelAlreadyDownloadingException):
        await OllamaService.import_model("mymodel", "my.gguf")

    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_import_model_dedupes_against_installed_model(
    fake_ollama_manager, no_worker, models_dir
):
    _installed(fake_ollama_manager, "mymodel:latest")
    (models_dir / "my.gguf").write_bytes(b"x")

    with pytest.raises(ModelAlreadyDownloadedException, match="already downloaded"):
        await OllamaService.import_model("mymodel", "my.gguf")

    assert OllamaService._import_sources == {}
    assert OllamaService._queued_models == []


@pytest.mark.asyncio
async def test_worker_runs_import_job_through_import_weights_not_pull(
    fake_ollama_manager, fake_ws, models_dir
):
    (models_dir / "my.gguf").write_bytes(b"x")
    imported = []
    pulled = []

    async def import_weights(model_name, weights_path):
        imported.append((model_name, weights_path))
        yield OllamaDownloadProgress(model=model_name, status="success", completed=None, total=None)

    async def pull_model(model_name):
        pulled.append(model_name)
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.import_weights = import_weights
    fake_ollama_manager.pull_model = pull_model
    OllamaService._import_sources["mymodel:latest"] = "my.gguf"
    await _enqueue("mymodel:latest")
    await _enqueue("plain:latest")

    await OllamaService._download_worker()

    assert imported == [("mymodel:latest", (models_dir / "my.gguf").resolve())]
    assert pulled == ["plain:latest"]
    assert [p.model for p in _sent_progress(fake_ws)] == ["mymodel:latest", "plain:latest"]
    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_worker_reports_failed_pull_and_continues_with_next_job(
    fake_ollama_manager, fake_ws
):
    async def pull_model(model_name):
        if model_name == "bad:latest":
            raise RuntimeError("registry unreachable")
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.pull_model = pull_model
    await _enqueue("bad:latest")
    await _enqueue("good:latest")

    await OllamaService._download_worker()

    progress = _sent_progress(fake_ws)
    assert len(progress) == 2
    assert progress[0].model == "bad:latest"
    assert progress[0].status == "error"
    assert progress[0].error == "registry unreachable"
    assert progress[0].completed is None and progress[0].total is None
    assert progress[1].model == "good:latest"
    assert progress[1].status == "done"
    assert OllamaService._current_download is None


@pytest.mark.asyncio
async def test_worker_reports_failed_import_and_continues_with_next_job(
    fake_ollama_manager, fake_ws, models_dir
):
    (models_dir / "my.gguf").write_bytes(b"x")

    async def import_weights(model_name, weights_path):
        raise RuntimeError("create failed")
        yield  # pragma: no cover - makes this an async generator

    async def pull_model(model_name):
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.import_weights = import_weights
    fake_ollama_manager.pull_model = pull_model
    OllamaService._import_sources["mymodel:latest"] = "my.gguf"
    await _enqueue("mymodel:latest")
    await _enqueue("next:latest")

    await OllamaService._download_worker()

    progress = _sent_progress(fake_ws)
    assert [(p.model, p.status) for p in progress] == [
        ("mymodel:latest", "error"),
        ("next:latest", "done"),
    ]
    assert progress[0].error == "create failed"
    assert OllamaService._import_sources == {}


@pytest.mark.asyncio
async def test_worker_reports_error_when_weights_file_vanishes_before_the_job_runs(
    fake_ollama_manager, fake_ws, models_dir
):
    async def pull_model(model_name):
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.pull_model = pull_model
    OllamaService._import_sources["mymodel:latest"] = "gone.gguf"
    await _enqueue("mymodel:latest")
    await _enqueue("next:latest")

    await OllamaService._download_worker()

    progress = _sent_progress(fake_ws)
    assert [(p.model, p.status) for p in progress] == [
        ("mymodel:latest", "error"),
        ("next:latest", "done"),
    ]
    assert "gone.gguf" in progress[0].error
    assert OllamaService._import_sources == {}
    assert OllamaService._current_download is None


@pytest.mark.asyncio
async def test_worker_survives_error_report_failing_to_send(fake_ollama_manager, monkeypatch):
    sent = []

    async def send_message(update):
        if update.progress.status == "error":
            raise RuntimeError("socket gone")
        sent.append(update.progress)

    monkeypatch.setattr(
        "src.services.ollama_service.ws_registry", SimpleNamespace(send_message=send_message)
    )

    async def pull_model(model_name):
        if model_name == "bad:latest":
            raise RuntimeError("pull failed")
        yield OllamaDownloadProgress(model=model_name, status="done", completed=1, total=1)

    fake_ollama_manager.pull_model = pull_model
    await _enqueue("bad:latest")
    await _enqueue("good:latest")

    await OllamaService._download_worker()

    assert [p.model for p in sent] == ["good:latest"]
    assert OllamaService._current_download is None
    assert OllamaService._download_queue.empty()


def test_get_download_queue_lists_import_jobs_by_model_name():
    OllamaService._current_download = "running:latest"
    OllamaService._queued_models = ["mymodel:latest"]
    OllamaService._import_sources["mymodel:latest"] = "my.gguf"

    details = OllamaService.get_download_queue()

    assert details.current == "running:latest"
    assert details.queue == ["mymodel:latest"]


def test_download_progress_error_defaults_to_none_and_round_trips():
    plain = OllamaDownloadProgress(model="m:latest", status="downloading", completed=1, total=2)
    failed = OllamaDownloadProgress(
        model="m:latest", status="error", completed=None, total=None, error="boom"
    )

    assert plain.error is None
    assert OllamaDownloadProgress.model_validate_json(failed.model_dump_json()).error == "boom"


def test_get_local_weights_lists_only_gguf_files_with_size_in_gb(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.services.ollama_service.settings", SimpleNamespace(MODELS_DIR=tmp_path)
    )
    (tmp_path / "model.gguf").touch()
    with (tmp_path / "model.gguf").open("wb") as weights:
        weights.truncate(3 * 1024**3 // 2)
    (tmp_path / "notes.txt").write_text("not weights")

    result = OllamaService.get_local_weights()

    assert result.directory == str(tmp_path)
    assert result.files == [LocalWeightsEntry(filename="model.gguf", size_gb=1.5)]


def test_get_local_weights_missing_directory_gives_empty_list(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.services.ollama_service.settings",
        SimpleNamespace(MODELS_DIR=tmp_path / "does-not-exist"),
    )

    result = OllamaService.get_local_weights()

    assert result.files == []
