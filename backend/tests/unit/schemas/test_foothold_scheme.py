import uuid

from src.schemas.attack_vector_scheme import AttackVectorStatus
from src.schemas.foothold_scheme import (
    Foothold,
    FootholdAttackVector,
    ResponseFoothold,
    ResponseFootholdAttackVector,
)


def make_foothold(**overrides) -> Foothold:
    fields = dict(
        host="10.0.0.5",
        username="bob",
        project_id=uuid.uuid4(),
        target_id=uuid.uuid4(),
    )
    fields.update(overrides)
    return Foothold(**fields)


def make_foothold_attack_vector(**overrides) -> FootholdAttackVector:
    fields = dict(
        name="writable cron.d",
        description="writable /etc/cron.d entry",
        foothold_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        target_id=uuid.uuid4(),
    )
    fields.update(overrides)
    return FootholdAttackVector(**fields)


def test_foothold_defaults():
    foothold = make_foothold()

    assert foothold.protocol == "ssh"
    assert foothold.scouted is False
    assert foothold.reachable is True
    assert foothold.unreachable_reason is None
    assert foothold.password_encrypted is None
    assert foothold.discovered_by_run_id is None
    assert foothold.test_session_id is None


def test_response_foothold_never_includes_password_encrypted():
    password_bytes = b"super-secret-password-bytes"
    foothold = make_foothold(password_encrypted=password_bytes)

    response = ResponseFoothold.model_validate(foothold)
    dump = response.model_dump()

    assert "password_encrypted" not in dump
    assert password_bytes not in str(dump).encode()


def test_response_foothold_round_trips_its_other_fields():
    foothold = make_foothold(
        protocol="ssh",
        username="alice",
        scouted=True,
        reachable=False,
        unreachable_reason="connection refused",
    )

    response = ResponseFoothold.model_validate(foothold)

    assert response.host == foothold.host
    assert response.username == "alice"
    assert response.scouted is True
    assert response.reachable is False
    assert response.unreachable_reason == "connection refused"
    assert response.id == foothold.id
    assert response.project_id == foothold.project_id
    assert response.target_id == foothold.target_id


def test_foothold_attack_vector_defaults():
    vector = make_foothold_attack_vector()

    assert vector.status == AttackVectorStatus.PENDING
    assert vector.discovered_by_run_id is None
    assert vector.assigned_run_id is None
    assert vector.result_summary is None
    assert vector.linked_vulnerability_id is None


def test_response_foothold_attack_vector_round_trips_its_fields():
    vector = make_foothold_attack_vector(
        status=AttackVectorStatus.TESTING, result_summary="in progress"
    )

    response = ResponseFootholdAttackVector.model_validate(vector)

    assert response.name == "writable cron.d"
    assert response.port is None
    assert response.description == vector.description
    assert response.status == AttackVectorStatus.TESTING
    assert response.result_summary == "in progress"
    assert response.id == vector.id
    assert response.foothold_id == vector.foothold_id
    assert response.project_id == vector.project_id
    assert response.target_id == vector.target_id
