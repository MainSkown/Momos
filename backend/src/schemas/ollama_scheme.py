from pathlib import Path
from typing import Literal, Optional
from pydantic import BaseModel, model_validator
import json
import re

def parse_parameter_size(param_str: str | None) -> float:
    """Converts string to float - B. Falls back to 0.0 for anything that
    isn't a clean billions/millions-scale number instead of letting a
    malformed match (e.g. "1.2.3B") raise out of float()."""
    if not param_str:
        return 0.0

    billions_match = re.search(r"([\d.]+)\s*B", param_str, re.IGNORECASE)
    if billions_match:
        try:
            return float(billions_match.group(1))
        except ValueError:
            return 0.0

    millions_match = re.search(r"([\d.]+)\s*M", param_str, re.IGNORECASE)
    if millions_match:
        try:
            return float(millions_match.group(1)) / 1000
        except ValueError:
            return 0.0

    return 0.0

class OllamaQueueDetails(BaseModel):
    current: str | None
    queue: list[str]

class OllamaDownloadProgress(BaseModel):
    model: str # name   
    status: str # downloading / error
    completed: int | None 
    total: int | None
    error: str | None = None


class OllamaModelName(BaseModel):
    model_name: str


class OllamaModelData(BaseModel):
    # Base identification
    family: str
    name: str
    # Groups quantization variants of the same model under one catalogue
    # identity (e.g. "qwen2.5:32b" and "qwen2.5:32b-instruct-q2_K" share a
    # base_name) so the dashboard can render them as one card with a
    # quantization picker instead of one card per variant.
    base_name: Optional[str] = None
    quantization: Optional[str] = None

    # Sizing & Specs
    parameters_size_b: float
    thinking: bool
    context_window: int  # Raw token count
    size_gb: float  # Disk footprint in GB
    recommended: Optional[Literal["parsing", "agent"]] = None

    @model_validator(mode="after")
    def _default_base_name_to_name(self) -> "OllamaModelData":
        if not self.base_name:
            self.base_name = self.name
        return self


class OllamaModelsList(BaseModel):
    models: list[OllamaModelData]
    
def export_json_schema(output_path: Path = Path("models.schema.json")):
    schema = OllamaModelsList.model_json_schema()
    output_path.write_text(json.dumps(schema, indent=2))

class LocalWeightsEntry(BaseModel):
    filename: str
    size_gb: float


class LocalWeightsList(BaseModel):
    directory: str
    files: list[LocalWeightsEntry]


class ImportModelRequest(BaseModel):
    model_name: str
    weights_file: str


class ModelJobAccepted(BaseModel):
    status: str
    message: str
    # Normalized name (e.g. "llama3" -> "llama3:latest"): the same name the
    # websocket progress updates carry, so the dashboard can match them.
    model_name: str
