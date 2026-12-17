from pathlib import Path
from typing import AsyncGenerator, Optional
from src.schemas import OllamaDownloadProgress
from ollama import AsyncClient
from . import settings


class OllamaManager:
    """Single resolved-connection source of truth for talking to Ollama -
    see docs/plans/milestone-3-remote-ollama-connection.md's Scope note
    point 1. `base_url`/`headers` always reflect the last `reconfigure()`
    call (or these constructor defaults if it was never called); callers
    outside this module (e.g. Agent) read them instead of settings.ollama_url
    directly, so a saved Remote connection is visible everywhere without
    each caller re-resolving it itself."""

    def __init__(self):
        self.base_url = settings.ollama_url
        self.headers: dict[str, str] = {}
        self.client = AsyncClient(settings.ollama_url)

    async def reconfigure(
        self, base_url: str, headers: Optional[dict] = None, timeout: Optional[float] = None
    ) -> None:
        """Repoints every subsequent call through this manager at a
        different Ollama server - called on every connection save
        (Local or Remote) and once at boot if a Remote connection was
        already saved. `timeout=None` preserves AsyncClient's own default
        (no override passed through) rather than inventing a new one, so
        a Local save/boot stays byte-for-byte today's behavior.

        Closes the client it replaces: ollama.AsyncClient wraps an httpx
        connection pool that GC can't clean up for us (no sync __del__ can
        run httpx's async aclose(), which AsyncClient.close() awaits
        internally), so dropping the reference without awaiting close()
        leaks one pool per Local<->Remote toggle over the life of this
        (long-running) process."""
        old_client = self.client

        self.base_url = base_url
        self.headers = headers or {}

        client_kwargs = {"headers": self.headers}
        if timeout is not None:
            client_kwargs["timeout"] = timeout

        self.client = AsyncClient(base_url, **client_kwargs)
        await old_client.close()

    async def list_models(self):
        try:
            model_list = await self.client.list()
            return model_list
        except Exception as e:
            raise RuntimeError(f"Could not list available models: {str(e)}")

    async def pull_model(
        self, model_name: str
    ) -> AsyncGenerator[OllamaDownloadProgress, None]:
        try:
            response = await self.client.pull(model_name, stream=True)

            async for progress in response:
                completed = progress.completed
                total = progress.total

                yield OllamaDownloadProgress(
                    model=model_name,
                    status=progress.status if progress.status != None else "",
                    completed=completed,
                    total=total,
                )

        except Exception as e:
            raise RuntimeError(
                f"Could not pull requested model: {model_name}, {str(e)}"
            )

    async def import_weights(
        self, model_name: str, weights_path: Path
    ) -> AsyncGenerator[OllamaDownloadProgress, None]:
        try:
            # create_blob hashes and uploads the whole file in a single await with no
            # progress, so emit a status first or the UI has nothing to show meanwhile.
            yield OllamaDownloadProgress(
                model=model_name, status="uploading weights", completed=None, total=None
            )
            digest = await self.client.create_blob(weights_path)
            stream = await self.client.create(
                model_name, files={weights_path.name: digest}, stream=True
            )

            async for progress in stream:
                yield OllamaDownloadProgress(
                    model=model_name,
                    status=progress.status or "",
                    completed=progress.completed,
                    total=progress.total,
                )

        except Exception as e:
            raise RuntimeError(
                f"Could not import weights as model: {model_name}, {str(e)}"
            )

    async def delete_model(self, model_name: str):
        try:
            await self.client.delete(model_name)
        except Exception as e:
            raise RuntimeError(
                f"Could not delete requested model: {model_name}, {str(e)}"
            )

    async def show(self, model_name: str):
        try:
            return await self.client.show(model_name)
        except Exception as e:
            raise RuntimeError(
                f"Could not show requested model: {model_name}, {str(e)}"
            )

    async def get_model_capabilities(self, model_name: str) -> dict:
        """Single source of truth for the "does this model natively
        support reasoning/thinking, and how big is its context window"
        heuristics - see capabilities_from_show_info below for the actual
        detection logic (pulled out as a pure function so a caller that
        already has a show() result, like OllamaService.get_models_list(),
        can reuse it without a second network round-trip). Used by
        Agent.changeModel so reasoning isn't hardcoded on for every model
        regardless of whether its own chat template actually supports it -
        a non-reasoning model forced into reasoning=True can return
        empty/garbled output."""
        show_info = await self.show(model_name)
        return capabilities_from_show_info(model_name, show_info)


def capabilities_from_show_info(model_name: str, show_info) -> dict:
    """Pure detection logic behind OllamaManager.get_model_capabilities -
    Ollama doesn't expose a clean boolean capability for "does this model
    support reasoning" on every server version, hence the name/modelfile
    heuristic as a fallback alongside the real capability flag.

    Returns {"thinking": bool, "context_window": int} - context_window
    falls back to 2048 (a conservative floor, not a real default any
    current model actually ships with) if model_info has no
    "*.context_length" key to read it from."""
    # NOTE: the installed `ollama` client's ShowResponse declares this field
    # as `modelinfo: ... = Field(alias='model_info')` - "model_info" is only
    # the Pydantic *alias* (used for (de)serialization), never a real
    # attribute name, so `getattr(show_info, "model_info", {})` always
    # misses and silently returns {}. Read the real attribute instead.
    model_info = getattr(show_info, "modelinfo", {}) or {}
    context_window = next(
        (v for k, v in model_info.items() if k.endswith(".context_length")),
        2048,
    )

    # Prefer Ollama's own reported capability list when the server provides
    # one; the model-name allowlist remains as a fallback for servers/models
    # that don't populate `capabilities`. Deliberately NOT a substring check
    # against the model's Modelfile text - that previously false-positived
    # on any model whose system prompt/template merely mentioned the word
    # "thinking" (e.g. "think step by step") without actually supporting
    # reasoning mode.
    capabilities = getattr(show_info, "capabilities", None) or []
    thinking = any(
        [
            "thinking" in capabilities,
            "deepseek-r1" in model_name.lower(),
            "qwq" in model_name.lower(),
        ]
    )

    return {"thinking": thinking, "context_window": int(context_window)}


ollama_manager = OllamaManager()
