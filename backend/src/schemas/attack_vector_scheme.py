import uuid
from enum import Enum
from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, ConfigDict
from sqlmodel import SQLModel, Field, Relationship, Column, DateTime
from sqlalchemy import ARRAY, String
from . import Target

MAX_VECTOR_NAME_LENGTH = 80
MAX_VECTOR_DESCRIPTION_LENGTH = 2000
MIN_PORT = 1
MAX_PORT = 65535


class AttackVectorStatus(str, Enum):
    PENDING = "pending"
    TESTING = "testing"
    TESTED_VULNERABLE = "tested_vulnerable"
    TESTED_NOT_VULNERABLE = "tested_not_vulnerable"
    # Also the terminal state for a vector nothing could ever test (e.g. the
    # pentesting role lacks the tool a vector needs) - reported here with
    # the reasoning rather than a separate "skipped" bin, since it's the
    # same "we don't have a verdict" shape as every other inconclusive case.
    INCONCLUSIVE = "inconclusive"


class VectorContentBase(SQLModel):
    name: str
    port: Optional[int] = None
    # A concrete, specific candidate (e.g. "vsftpd 2.3.4 on port 21 - check
    # for the known backdoor") - see scouting_starting_prompt's own
    # propose_attack_vector guidance in project_scheme.py. Not a vague
    # "check this port" note.
    description: str


class VectorProposal(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(
        min_length=1,
        max_length=MAX_VECTOR_NAME_LENGTH,
        description="Short label for the candidate, e.g. 'vsftpd 2.3.4 backdoor'.",
    )
    port: Optional[int] = Field(
        default=None,
        ge=MIN_PORT,
        le=MAX_PORT,
        description="The TCP/UDP port this vector concerns. Omit or null if it is not tied to one port.",
    )
    description: str = Field(
        min_length=1,
        max_length=MAX_VECTOR_DESCRIPTION_LENGTH,
        description=(
            "What was observed (the command run and its key output lines, version or banner "
            "evidence) and exactly what to test next, so the agent that tests it does not "
            "repeat the enumeration."
        ),
    )


class AttackVectorBase(VectorContentBase):
    status: AttackVectorStatus = AttackVectorStatus.PENDING
    # The agent_run that proposed this vector - either the scouting run, or
    # a pentesting run that surfaced it mid-exploitation (see pentesting's
    # report_outcome new_vectors). Nullable only because this table has no
    # other legitimate way to create a row without one; never actually left
    # unset in practice.
    discovered_by_run_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="agentrun.id"
    )
    # The pentesting run currently (or most recently) assigned to test this
    # vector - set when the orchestrator dispatches it, read by the
    # reporting role (via this field, not a hand-carried argument - see
    # reporting_starting_prompt) to pull that run's full log transcript.
    assigned_run_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="agentrun.id"
    )
    # The pentesting agent's own short summary from report_outcome - for
    # the orchestrator's cheap scheduling/requeue decisions only. The real
    # evidence for writing a proof_of_concept is the assigned run's full
    # persisted log (AgentLog rows for assigned_run_id), not this field -
    # see reporting_starting_prompt in project_scheme.py.
    result_summary: Optional[str] = None
    # Set once the reporting role successfully records a Vulnerability from
    # this vector's assigned run - see report_vulnerability.
    linked_vulnerability_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="vulnerability.id"
    )
    # Which TestSession this vector belongs to - stamped at creation time
    # (scouting_tools.py/single_agent_vector_tools.py/pentesting_tools.py,
    # via run_registry.current_session_for_target), never snapshot-copied.
    # A fresh start no longer deletes a target's previous vectors (see
    # agent_service.start_agent) - this is what still keeps the live board/
    # until_vectors_checked scoped to only the current session instead of
    # every past one too - see DatabaseManager.get_attack_vectors_for_target.
    session_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="testsession.id", index=True
    )
    # Tool groups approved for this vector beyond what the project's
    # enabled_tools (and the orchestrator's per-dispatch narrowing) would
    # otherwise allow. Persists across redispatches of the same vector and
    # only ever grows - nothing auto-clears it. Set by request_tool_access.
    extra_tool_groups: Optional[List[str]] = Field(
        default=None, sa_column=Column(ARRAY(String))
    )


class AttackVector(AttackVectorBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    project_id: uuid.UUID = Field(foreign_key="project.id")
    target_id: uuid.UUID = Field(foreign_key="target.id", index=True)

    target: Target = Relationship(back_populates="attack_vectors")

    # timezone=True - see the same note in agent_log_scheme.py's created_at;
    # without it, the DB round-trip silently drops the UTC marker and the
    # frontend can misparse the resulting timestamp as local time.
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True)),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True)),
    )


class ResponseAttackVector(AttackVectorBase):
    id: uuid.UUID
    project_id: uuid.UUID
    target_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
