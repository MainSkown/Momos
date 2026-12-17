from dataclasses import dataclass
from pathlib import Path

from src.utils.exceptions import InvalidWeightsFileException, WeightsFileNotFoundException

_WEIGHTS_SUFFIX = ".gguf"
_PATH_SEPARATORS = ("/", "\\")


@dataclass(frozen=True)
class LocalWeightFile:
    filename: str
    size_bytes: int


def list_weights(directory: Path) -> list[LocalWeightFile]:
    if not directory.is_dir():
        return []
    weights = []
    for entry in directory.iterdir():
        if not _has_weights_suffix(entry.name):
            continue
        try:
            resolved = _resolve_inside(directory, entry.name)
        except (InvalidWeightsFileException, WeightsFileNotFoundException):
            continue
        weights.append(LocalWeightFile(filename=entry.name, size_bytes=resolved.stat().st_size))
    return sorted(weights, key=lambda weight: weight.filename)


def resolve_weights_file(directory: Path, filename: str) -> Path:
    _validate_filename(filename)
    return _resolve_inside(directory, filename)


def _has_weights_suffix(filename: str) -> bool:
    return filename.lower().endswith(_WEIGHTS_SUFFIX)


def _validate_filename(filename: str) -> None:
    if not filename:
        raise InvalidWeightsFileException("Weights filename must not be empty")
    if "\x00" in filename:
        raise InvalidWeightsFileException("Weights filename must not contain NUL bytes")
    if any(separator in filename for separator in _PATH_SEPARATORS):
        raise InvalidWeightsFileException("Weights filename must not contain path separators")
    if filename in (".", ".."):
        raise InvalidWeightsFileException("Weights filename must be a plain file name")
    if not _has_weights_suffix(filename):
        raise InvalidWeightsFileException(f"Weights filename must end with {_WEIGHTS_SUFFIX}")


def _resolve_inside(directory: Path, filename: str) -> Path:
    resolved_directory = directory.resolve()
    resolved = (resolved_directory / filename).resolve()
    if not resolved.is_relative_to(resolved_directory):
        raise InvalidWeightsFileException("Weights file resolves outside the models folder")
    if not resolved.is_file():
        raise WeightsFileNotFoundException(f"Weights file not found: {filename}")
    return resolved
