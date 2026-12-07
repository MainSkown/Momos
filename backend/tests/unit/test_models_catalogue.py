"""Guards backend/models_list.json, the curated downloadable-models
catalogue served by GET /ollama/downloadable_models - a typo'd base_name
(Milestone 3b, part Q3's quantization-variant grouping key) would silently
orphan a variant into its own single-card group in the dashboard instead
of raising, so this is asserted directly against the real file rather than
only against a schema shape."""

from pathlib import Path

from src.schemas import OllamaModelsList

CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "models_list.json"


def _load_catalogue() -> OllamaModelsList:
    return OllamaModelsList.model_validate_json(CATALOGUE_PATH.read_text())


def test_models_list_json_parses_as_ollama_models_list():
    catalogue = _load_catalogue()

    assert len(catalogue.models) > 0


def test_every_variant_base_name_resolves_to_a_real_catalogue_entry():
    catalogue = _load_catalogue()
    names = {model.name for model in catalogue.models}

    for model in catalogue.models:
        if model.base_name != model.name:
            assert model.base_name in names, (
                f"{model.name!r} points at base_name {model.base_name!r}, "
                "which isn't any entry's own name in models_list.json"
            )
