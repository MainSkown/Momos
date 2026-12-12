import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field, Column, DateTime
from sqlalchemy import LargeBinary
from .attack_vector_scheme import AttackVectorStatus


class FootholdBase(SQLModel):
    host: str
    protocol: str = "ssh"
    username: str
    # Encrypted via encryption_service.encrypt_secret - see
    # OllamaConnectionSettingsBase.remote_api_key_encrypted for the same
    # column shape and the same reasoning (never stored or logged in
    # plaintext). Never exposed on ResponseFoothold below - see its own
    # comment on why that class re-declares every other field instead of
    # inheriting this one.
    password_encrypted: Optional[bytes] = Field(default=None, sa_column=Column(LargeBinary))
    # Whether run_foothold_scouting has completed at least once for this
    # Foothold - set by orchestrator_tools.py on completion, read by
    # OrchestratorAgent._is_done to decide whether this Foothold still
    # blocks completion.
    scouted: bool = False
    # False once open_foothold_session's own reconnect attempt (at the
    # start of a FootholdScoutingAgent/FootholdPentestingAgent run) fails -
    # an unreachable Foothold is terminal and never retried automatically.
    reachable: bool = True
    unreachable_reason: Optional[str] = None
    # The pentesting run whose open_foothold_session call created this row.
    discovered_by_run_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="agentrun.id"
    )
    # Which TestSession this Foothold belongs to - same scoping convention
    # as AttackVectorBase.session_id, stamped at creation time.
    test_session_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="testsession.id", index=True
    )


class Foothold(FootholdBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    project_id: uuid.UUID = Field(foreign_key="project.id")
    target_id: uuid.UUID = Field(foreign_key="target.id", index=True)

    # timezone=True - see the same note in AttackVector's own created_at;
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


class ResponseFoothold(SQLModel):
    # Deliberately NOT FootholdBase(...) - inheriting it would pull in
    # password_encrypted, which must never be serialized to the API. Every
    # other FootholdBase field is re-declared here by hand instead, the
    # stronger of the two patterns Milestone 3 used (see
    # OllamaConnectionPublic's own comment on the same trade-off).
    host: str
    protocol: str
    username: str
    scouted: bool
    reachable: bool
    unreachable_reason: Optional[str]
    discovered_by_run_id: Optional[uuid.UUID]
    test_session_id: Optional[uuid.UUID]
    id: uuid.UUID
    project_id: uuid.UUID
    target_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True, "json_schema_extra": {"title": "Foothold"}}


class FootholdAttackVectorBase(SQLModel):
    # A concrete, specific candidate found during local enumeration of this
    # Foothold - see foothold_scouting_starting_prompt's own
    # propose_foothold_vector guidance in project_scheme.py.
    description: str
    status: AttackVectorStatus = AttackVectorStatus.PENDING
    discovered_by_run_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="agentrun.id"
    )
    assigned_run_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="agentrun.id"
    )
    result_summary: Optional[str] = None
    linked_vulnerability_id: Optional[uuid.UUID] = Field(
        default=None, foreign_key="vulnerability.id"
    )


class FootholdAttackVector(FootholdAttackVectorBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    foothold_id: uuid.UUID = Field(foreign_key="foothold.id", index=True)
    project_id: uuid.UUID = Field(foreign_key="project.id")
    target_id: uuid.UUID = Field(foreign_key="target.id", index=True)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True)),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True)),
    )


class ResponseFootholdAttackVector(FootholdAttackVectorBase):
    id: uuid.UUID
    foothold_id: uuid.UUID
    project_id: uuid.UUID
    target_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {"title": "FootholdAttackVector"},
    }
