"""Unit tests for backend/src/core/local_weights.py - listing and resolving GGUF
files inside the mounted models folder, including path-traversal rejection."""

from pathlib import Path

import pytest

from src.core.local_weights import LocalWeightFile, list_weights, resolve_weights_file
from src.utils.exceptions import InvalidWeightsFileException, WeightsFileNotFoundException


@pytest.fixture
def models_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "models"
    directory.mkdir()
    return directory


@pytest.fixture
def outside_gguf(tmp_path: Path) -> Path:
    outside = tmp_path / "outside.gguf"
    outside.write_bytes(b"secret")
    return outside


def test_list_weights_returns_only_gguf_files_with_sizes(models_dir):
    (models_dir / "a.gguf").write_bytes(b"12345")
    (models_dir / "notes.txt").write_text("x")
    (models_dir / "model.bin").write_bytes(b"x")
    (models_dir / "sub").mkdir()
    (models_dir / "sub" / "nested.gguf").write_bytes(b"x")

    assert list_weights(models_dir) == [LocalWeightFile(filename="a.gguf", size_bytes=5)]


def test_list_weights_extension_is_case_insensitive(models_dir):
    (models_dir / "Upper.GGUF").write_bytes(b"x")

    assert [w.filename for w in list_weights(models_dir)] == ["Upper.GGUF"]


def test_list_weights_missing_directory_returns_empty(tmp_path):
    assert list_weights(tmp_path / "does-not-exist") == []


def test_list_weights_is_sorted_by_filename(models_dir):
    for name in ("c.gguf", "a.gguf", "b.gguf"):
        (models_dir / name).write_bytes(b"x")

    assert [w.filename for w in list_weights(models_dir)] == ["a.gguf", "b.gguf", "c.gguf"]


def test_list_weights_omits_symlink_escaping_directory(models_dir, outside_gguf):
    (models_dir / "link.gguf").symlink_to(outside_gguf)

    assert list_weights(models_dir) == []


def test_list_weights_includes_symlink_to_file_inside_directory(models_dir):
    (models_dir / "real.gguf").write_bytes(b"abc")
    (models_dir / "alias.gguf").symlink_to(models_dir / "real.gguf")

    assert [w.filename for w in list_weights(models_dir)] == ["alias.gguf", "real.gguf"]


def test_list_weights_omits_directory_named_like_gguf(models_dir):
    (models_dir / "dir.gguf").mkdir()

    assert list_weights(models_dir) == []


def test_resolve_returns_real_path_of_file(models_dir):
    weights = models_dir / "model.gguf"
    weights.write_bytes(b"x")

    assert resolve_weights_file(models_dir, "model.gguf") == weights.resolve()


@pytest.mark.parametrize(
    "filename",
    [
        "../x.gguf",
        "/etc/passwd",
        "/etc/passwd.gguf",
        "a/b.gguf",
        "a\\b.gguf",
        "..",
        ".",
        "",
        "x.gguf\x00",
        "x\x00.gguf",
        "model.bin",
        "model",
    ],
)
def test_resolve_rejects_invalid_names(models_dir, filename):
    with pytest.raises(InvalidWeightsFileException):
        resolve_weights_file(models_dir, filename)


def test_resolve_rejects_traversal_even_when_target_exists(models_dir, outside_gguf):
    with pytest.raises(InvalidWeightsFileException):
        resolve_weights_file(models_dir, "../outside.gguf")


def test_resolve_valid_missing_name_is_not_found(models_dir):
    with pytest.raises(WeightsFileNotFoundException):
        resolve_weights_file(models_dir, "missing.gguf")


def test_resolve_rejects_symlink_escaping_directory(models_dir, outside_gguf):
    (models_dir / "link.gguf").symlink_to(outside_gguf)

    with pytest.raises(InvalidWeightsFileException):
        resolve_weights_file(models_dir, "link.gguf")


def test_resolve_allows_symlink_to_file_inside_directory(models_dir):
    real = models_dir / "real.gguf"
    real.write_bytes(b"x")
    (models_dir / "alias.gguf").symlink_to(real)

    assert resolve_weights_file(models_dir, "alias.gguf") == real.resolve()


def test_resolve_directory_named_like_gguf_is_not_resolvable(models_dir):
    (models_dir / "dir.gguf").mkdir()

    with pytest.raises((WeightsFileNotFoundException, InvalidWeightsFileException)):
        resolve_weights_file(models_dir, "dir.gguf")
