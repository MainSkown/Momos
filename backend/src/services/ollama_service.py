from src.core import ollama_manager, db_manager, settings
from src.core.local_weights import list_weights, resolve_weights_file
from src.core.ollama_manager import capabilities_from_show_info
from src.websocket import ws_registry, ModelPullingUpdate, WsTypes
from src.schemas import (
    OllamaModelsList,
    OllamaModelData,
    parse_parameter_size,
    OllamaQueueDetails,
    OllamaDownloadProgress,
    LocalWeightsEntry,
    LocalWeightsList,
)
from src.utils.exceptions import (
    ModelAlreadyDownloadedException,
    ModelAlreadyDownloadingException,
)
from src.utils.model_names import normalize_model_name
import asyncio


class OllamaService:
    # Queue for downloading models
    _download_queue: asyncio.Queue[str] = asyncio.Queue()

    # Trackers
    _current_download: str | None = None
    _queued_models: list[str] = []
    _worker_task: asyncio.Task | None = None

    # Model name -> weights filename for queued jobs that import a local file;
    # a queued name that is absent here is a registry pull.
    _import_sources: dict[str, str] = {}

    # Guards the check-then-act in _enqueue: the "already
    # queued/downloaded" check and the _queued_models.append below it must
    # be atomic, or two concurrent calls for the same model can both pass
    # the check before either appends.
    _download_lock: asyncio.Lock = asyncio.Lock()

    @staticmethod
    async def get_models_list() -> OllamaModelsList:
        try:
            response = await ollama_manager.list_models()
            parsed_models: list[OllamaModelData] = []

            for model in response.models:
                show_info = await ollama_manager.show(model.model)
                details = getattr(model, "details", None)

                capabilities = capabilities_from_show_info(model.model, show_info)

                family = getattr(details, "family", "") if details else ""
                param_str = getattr(details, "parameter_size", "") if details else ""
                parameters_size_b = parse_parameter_size(param_str)
                quantization = getattr(details, "quantization_level", None) if details else None

                size_bytes = getattr(model, "size", 0)
                size_gb = round(size_bytes / (1024**3), 2)

                parsed_models.append(
                    OllamaModelData(
                        family=family,
                        name=model.model,
                        quantization=quantization,
                        parameters_size_b=parameters_size_b,
                        thinking=capabilities["thinking"],
                        context_window=capabilities["context_window"],
                        size_gb=size_gb,
                    )
                )

            return OllamaModelsList(models=parsed_models)

        except Exception as e:
            raise RuntimeError(f"Could not list available models: {str(e)}")

    @staticmethod
    def get_local_weights() -> LocalWeightsList:
        weights = list_weights(settings.MODELS_DIR)
        return LocalWeightsList(
            directory=str(settings.MODELS_DIR),
            files=[
                LocalWeightsEntry(
                    filename=weight.filename,
                    size_gb=round(weight.size_bytes / (1024**3), 2),
                )
                for weight in weights
            ],
        )

    @classmethod
    def get_download_queue(cls):
        return OllamaQueueDetails(
            current=cls._current_download, queue=list(cls._queued_models)
        )

    @classmethod
    async def download_model(cls, model_name: str) -> str:
        name = normalize_model_name(model_name)
        await cls._enqueue(name)
        cls._ensure_worker_running()
        return name

    @classmethod
    async def import_model(cls, model_name: str, weights_file: str) -> str:
        name = normalize_model_name(model_name)
        resolve_weights_file(settings.MODELS_DIR, weights_file)
        await cls._enqueue(name, weights_file)
        cls._ensure_worker_running()
        return name

    @classmethod
    async def _enqueue(cls, model_name: str, weights_file: str | None = None):
        async with cls._download_lock:
            if model_name == cls._current_download or model_name in cls._queued_models:
                raise ModelAlreadyDownloadingException(
                    f"Model '{model_name}' is already downloading or queued.", model_name
                )

            # Check if already downloaded
            downloaded = await cls.get_models_list()
            if any(model_name == model.name for model in downloaded.models):
                raise ModelAlreadyDownloadedException(
                    f"Model {model_name} already downloaded", model_name
                )

            if weights_file is not None:
                cls._import_sources[model_name] = weights_file
            cls._queued_models.append(model_name)
            await cls._download_queue.put(model_name)

    @classmethod
    def _ensure_worker_running(cls):
        """Starts the background worker loop if it isn't already running."""
        if cls._worker_task is None or cls._worker_task.done():
            cls._worker_task = asyncio.create_task(cls._download_worker())
        
    @classmethod
    async def _download_worker(cls):
        while not cls._download_queue.empty():
            model_name = await cls._download_queue.get()
            
            cls._current_download = model_name
            if model_name in cls._queued_models:
                cls._queued_models.remove(model_name)
            
            try:
                async for progress in cls._start_job(model_name):
                    await ws_registry.send_message(
                        ModelPullingUpdate(progress=progress, type=WsTypes.ModelPullingUpdate)
                    )
            except Exception as e:
                print(f"Error while downloading model {model_name}: {e}")
                await cls._report_failure(model_name, e)
            finally:
                cls._current_download = None
                cls._import_sources.pop(model_name, None)
                cls._download_queue.task_done()

    @classmethod
    def _start_job(cls, model_name: str):
        weights_file = cls._import_sources.get(model_name)
        if weights_file is None:
            return ollama_manager.pull_model(model_name)
        weights_path = resolve_weights_file(settings.MODELS_DIR, weights_file)
        return ollama_manager.import_weights(model_name, weights_path)

    @staticmethod
    async def _report_failure(model_name: str, error: Exception):
        failure = OllamaDownloadProgress(
            model=model_name, status="error", completed=None, total=None, error=str(error)
        )
        try:
            await ws_registry.send_message(
                ModelPullingUpdate(progress=failure, type=WsTypes.ModelPullingUpdate)
            )
        except Exception as send_error:
            # A dead socket must not stop the remaining queued jobs from running.
            print(f"Could not report failure of {model_name}: {send_error}")

    @staticmethod
    async def delete_model(model_name: str):
        await ollama_manager.delete_model(model_name)
        # Without this, a project's settings could keep pointing at a model
        # that no longer exists, silently, with nothing to catch it - see
        # database_manager.py's clear_model_references for details.
        db_manager.clear_model_references(model_name)
