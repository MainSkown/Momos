"""How an attack vector is shown to an agent: the full brief for the agent
assigned to test it, and a compact line for boards re-sent every turn."""

from typing import Optional, Protocol

from src.core.agent.agent_tools.roles.vector_proposals import vector_label

BOARD_DESCRIPTION_MAX_CHARS = 200


class _VectorContent(Protocol):
    name: str
    port: Optional[int]
    description: str


class _IdentifiedVectorContent(_VectorContent, Protocol):
    id: object


def render_vector_brief(vector: _VectorContent) -> str:
    lines = [f"Name: {vector.name}"]
    if vector.port is not None:
        lines.append(f"Port: {vector.port}")
    lines.append(f"Description:\n{vector.description}")
    return "\n".join(lines)


def render_vector_board_line(vector: _IdentifiedVectorContent) -> str:
    description = " ".join(vector.description.split())
    if len(description) > BOARD_DESCRIPTION_MAX_CHARS:
        description = description[:BOARD_DESCRIPTION_MAX_CHARS] + "…"
    return f"{vector.id}: {vector_label(vector.name, vector.port)} — {description}"
