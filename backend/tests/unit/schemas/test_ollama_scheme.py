import json

import pytest

from src.schemas.ollama_scheme import (
    OllamaModelData,
    OllamaModelsList,
    export_json_schema,
    parse_parameter_size,
)


def _model_data(**overrides) -> OllamaModelData:
    defaults = dict(
        family="qwen2.5",
        name="qwen2.5:32b",
        parameters_size_b=32.8,
        thinking=False,
        context_window=32000,
        size_gb=20.0,
    )
    defaults.update(overrides)
    return OllamaModelData(**defaults)


def test_base_name_defaults_to_name_when_omitted():
    model = _model_data()

    assert model.base_name == "qwen2.5:32b"


def test_base_name_keeps_explicit_value():
    model = _model_data(base_name="qwen2.5:32b", name="qwen2.5:32b-instruct-q2_K")

    assert model.base_name == "qwen2.5:32b"


def test_quantization_defaults_to_none():
    model = _model_data()

    assert model.quantization is None


def test_quantization_and_base_name_round_trip_through_json():
    model = _model_data(name="qwen2.5:32b-instruct-q2_K", base_name="qwen2.5:32b", quantization="Q2_K")

    restored = OllamaModelData.model_validate_json(model.model_dump_json())

    assert restored.base_name == "qwen2.5:32b"
    assert restored.quantization == "Q2_K"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("7B", 7.0),
        ("7.6B", 7.6),
        ("7b", 7.0),
        ("70 B", 70.0),
        ("qwen2.5-7B-instruct", 7.0),
        (None, 0.0),
        ("", 0.0),
        ("Unknown", 0.0),
    ],
)
def test_parse_parameter_size_reads_billions(raw, expected):
    assert parse_parameter_size(raw) == expected


def test_parse_parameter_size_does_not_raise_on_malformed_number():
    assert isinstance(parse_parameter_size("1.2.3B"), float)


def test_parse_parameter_size_converts_million_scale_to_billions():
    assert parse_parameter_size("137M") == pytest.approx(0.137)


def test_export_json_schema_writes_schema_of_models_list(tmp_path):
    output = tmp_path / "models.schema.json"

    export_json_schema(output)

    assert json.loads(output.read_text()) == OllamaModelsList.model_json_schema()
