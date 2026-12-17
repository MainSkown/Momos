from pathlib import Path
from typing import Optional
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Database
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    
    # Ollama
    OLLAMA_HOST: str
    OLLAMA_PORT: int

    # Upper bound on the num_ctx requested from Ollama for any model, used
    # whenever a project hasn't set its own override (ProjectSettings.
    # max_context_window) - see Agent.changeModel/agent_service.py's
    # _prepare_and_run. 256k covers the native context of essentially every
    # current 8B-class model (e.g. qwen3:8b) without an operator having to
    # raise anything; lower it via .env on hardware that can't afford the
    # KV-cache allocation a very large context implies.
    DEFAULT_MAX_CONTEXT_WINDOW: int = 262144

    # Hard ceiling on how many agent LLM instances may run at once, across
    # the WHOLE backend (every project) - the real hardware constraint
    # (one GPU, limited VRAM) a project's own ProjectSettings.
    # max_concurrent_agents request can never exceed. See agent_service.py's
    # _acquire_agent_slot: effective slots for a project = min(that
    # project's own setting, this value). Same shape/reasoning as
    # DEFAULT_MAX_CONTEXT_WINDOW above - a global default a per-project
    # setting can't override past, lowered via .env on hardware that can
    # only realistically run one model at a time (the actual default this
    # project ships with, since most local setups are exactly that).
    GLOBAL_MAX_CONCURRENT_AGENTS: int = 1

    # Fernet key for encrypting secrets at rest (e.g. a saved remote Ollama
    # connection's API key). Optional at the type level because Settings()
    # is constructed before encryption_service.ensure_encryption_key_provisioned()
    # has a chance to run and self-provision one on first boot - see
    # docs/plans/milestone-3-remote-ollama-connection.md Part E.
    APP_ENCRYPTION_KEY: Optional[str] = None

    # Read-only folder of local .gguf weights the dashboard can import; mounted
    # from ./data/models on the host by docker-compose.yml.
    MODELS_DIR: Path = Path("/data/models")

    # Tell Pydantic to look for the .env file in the root directory
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @property
    def database_url(self) -> str:
        """Constructs the SQLAlchemy connection string from env vars.
        Userinfo is percent-encoded (safe="" - '@'/':'/'/' in a credential
        must never pass through raw) since sqlalchemy.engine.make_url splits
        userinfo from host on the first unencoded '@'/':' it finds."""
        user = quote(self.POSTGRES_USER, safe="")
        password = quote(self.POSTGRES_PASSWORD, safe="")
        return (
            f"postgresql://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def ollama_url(self) -> str:
        host = quote(self.OLLAMA_HOST, safe="")
        return f"http://{host}:{self.OLLAMA_PORT}"


settings = Settings()