import pytest

from src.utils.exceptions import InvalidModelNameException
from src.utils.model_names import normalize_model_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  llama3  ", "llama3:latest"),
        ("llama3", "llama3:latest"),
        ("library/llama3", "library/llama3:latest"),
        ("hf.co/user/repo", "hf.co/user/repo:latest"),
        ("qwen3:8b", "qwen3:8b"),
        ("hf.co/user/repo:Q4_K_M", "hf.co/user/repo:Q4_K_M"),
        ("llama3.3:70b", "llama3.3:70b"),
        ("llama3:latest", "llama3:latest"),
        ("localhost:5000/ns/model", "localhost:5000/ns/model:latest"),
        ("localhost:5000/ns/model:v2", "localhost:5000/ns/model:v2"),
    ],
)
def test_normalize_model_name_returns_canonical_name(raw, expected):
    assert normalize_model_name(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "llama 3",
        "llama\n3",
        "llama\t3",
        "llama\x003",
        "llama3:",
        ":8b",
        "a" * 256,
    ],
)
def test_normalize_model_name_rejects_invalid_names(raw):
    with pytest.raises(InvalidModelNameException):
        normalize_model_name(raw)


def test_normalize_model_name_accepts_name_at_length_limit():
    name = "a" * 255
    assert normalize_model_name(name) == f"{name}:latest"
