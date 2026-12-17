from src.utils.exceptions import InvalidModelNameException

MAX_MODEL_NAME_LENGTH = 255
DEFAULT_TAG = "latest"


def normalize_model_name(raw: str) -> str:
    name = raw.strip()
    _validate_model_name(name)
    if _has_explicit_tag(name):
        return name
    return f"{name}:{DEFAULT_TAG}"


def _validate_model_name(name: str) -> None:
    if not name:
        raise InvalidModelNameException("Model name must not be empty")
    if len(name) > MAX_MODEL_NAME_LENGTH:
        raise InvalidModelNameException(
            f"Model name must be at most {MAX_MODEL_NAME_LENGTH} characters"
        )
    if any(not ch.isprintable() or ch.isspace() for ch in name):
        raise InvalidModelNameException("Model name must not contain whitespace or control characters")
    if name.startswith(":") or name.endswith(":"):
        raise InvalidModelNameException("Model name must not start or end with ':'")


def _has_explicit_tag(name: str) -> bool:
    if ":" not in name:
        return False
    tag = name.rsplit(":", 1)[1]
    return "/" not in tag
