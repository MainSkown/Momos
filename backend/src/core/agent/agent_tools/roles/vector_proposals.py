"""Persistence-free parts shared by every propose-attack-vector tool: the
dedup key, in-batch dedup, display label and result text."""

from typing import Callable, Optional, Sequence

from src.schemas.attack_vector_scheme import VectorProposal

VectorKey = tuple[str, Optional[int]]


def vector_key(name: str, port: Optional[int]) -> VectorKey:
    return (name.strip().casefold(), port)


def vector_label(name: str, port: Optional[int]) -> str:
    return name if port is None else f"{name} (port {port})"


def dedup_batch(
    proposals: Sequence[VectorProposal],
    is_known: Callable[[VectorProposal], bool],
) -> tuple[list[VectorProposal], list[VectorProposal]]:
    # is_known may register the proposal as a side effect, so it runs only
    # for the first occurrence of each key in the batch.
    new: list[VectorProposal] = []
    duplicates: list[VectorProposal] = []
    seen_in_batch: set[VectorKey] = set()
    for proposal in proposals:
        key = vector_key(proposal.name, proposal.port)
        if key in seen_in_batch or is_known(proposal):
            duplicates.append(proposal)
        else:
            new.append(proposal)
        seen_in_batch.add(key)
    return new, duplicates


def format_proposal_result(recorded: Sequence[str], duplicates: Sequence[str]) -> str:
    sections = []
    if recorded:
        lines = "\n".join(f"- {line}" for line in recorded)
        sections.append(f"Recorded {len(recorded)} attack vector(s):\n{lines}")
    if duplicates:
        lines = "\n".join(f"- {line}" for line in duplicates)
        sections.append(f"Skipped {len(duplicates)} already-proposed duplicate(s):\n{lines}")
    return "\n".join(sections)
