"""Foothold/FootholdAttackVector CRUD and the dedup unique index - real
Postgres via pg_container (see tests/integration/conftest.py). Mirrors
test_database_manager.py's own AttackVector coverage shape."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from src.schemas.foothold_scheme import Foothold, FootholdAttackVector
from src.schemas.project_scheme import Project
from src.schemas.target_scheme import Target
from src.schemas.test_session_scheme import TestSession


def _make_project(pg_container):
    return pg_container.add_project(Project(name="proj"))


def _make_target(pg_container, project_id):
    return pg_container.add_target(
        Target(project_id=project_id, name="target", ipv4=None, ipv6=None, description=None, ports=None)
    )


def _make_session(pg_container, project_id, target_id):
    with Session(pg_container.engine) as session:
        test_session = TestSession(
            project_id=project_id,
            target_id=target_id,
            pipeline_mode="multi_agent",
            max_concurrent_agents=1,
            base_model_name="",
            orchestrator_model_name="",
            scouting_model_name="",
            pentesting_model_name="",
            reporting_model_name="",
        )
        session.add(test_session)
        session.commit()
        session.refresh(test_session)
        return test_session


def _make_foothold(pg_container, project_id, target_id, **overrides):
    fields = dict(
        host="10.0.0.5",
        username="bob",
        project_id=project_id,
        target_id=target_id,
    )
    fields.update(overrides)
    return pg_container.add_foothold(Foothold(**fields))


def _make_foothold_attack_vector(pg_container, foothold_id, project_id, target_id, **overrides):
    fields = dict(
        name="writable cron entry",
        description="writable cron entry",
        foothold_id=foothold_id,
        project_id=project_id,
        target_id=target_id,
    )
    fields.update(overrides)
    return pg_container.add_foothold_attack_vector(FootholdAttackVector(**fields))


def test_add_and_get_foothold_round_trips_every_field_including_password(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    password_bytes = b"\x00\x01encrypted-bytes\xff"

    created = _make_foothold(
        pg_container,
        project.id,
        target.id,
        protocol="ssh",
        username="alice",
        password_encrypted=password_bytes,
        scouted=True,
        reachable=False,
        unreachable_reason="refused",
    )

    fetched = pg_container.get_foothold(created.id)

    assert fetched is not None
    assert fetched.host == "10.0.0.5"
    assert fetched.protocol == "ssh"
    assert fetched.username == "alice"
    assert fetched.password_encrypted == password_bytes
    assert fetched.scouted is True
    assert fetched.reachable is False
    assert fetched.unreachable_reason == "refused"
    assert fetched.project_id == project.id
    assert fetched.target_id == target.id


def test_get_footholds_for_target_scoped_by_session_id_only_returns_matching_session(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    session_a = _make_session(pg_container, project.id, target.id)
    session_b = _make_session(pg_container, project.id, target.id)

    matching = _make_foothold(
        pg_container, project.id, target.id, host="10.0.0.1", test_session_id=session_a.id
    )
    _make_foothold(
        pg_container, project.id, target.id, host="10.0.0.2", test_session_id=session_b.id
    )

    footholds = pg_container.get_footholds_for_target(target.id, session_id=session_a.id)

    assert [f.id for f in footholds] == [matching.id]


def test_update_foothold_persists_change_and_bumps_updated_at(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    foothold = _make_foothold(pg_container, project.id, target.id)
    original_updated_at = foothold.updated_at

    foothold.scouted = True
    updated = pg_container.update_foothold(foothold)

    assert updated.scouted is True
    assert updated.updated_at > original_updated_at

    fetched = pg_container.get_foothold(foothold.id)
    assert fetched.scouted is True


def test_add_and_get_foothold_attack_vector_round_trips(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    foothold = _make_foothold(pg_container, project.id, target.id)

    created = _make_foothold_attack_vector(
        pg_container, foothold.id, project.id, target.id, description="sudo misconfig"
    )

    fetched = pg_container.get_foothold_attack_vector(created.id)

    assert fetched is not None
    assert fetched.description == "sudo misconfig"
    assert fetched.foothold_id == foothold.id
    assert fetched.project_id == project.id
    assert fetched.target_id == target.id


def test_get_foothold_attack_vectors_for_foothold_scoped_and_ordered(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    foothold = _make_foothold(pg_container, project.id, target.id)
    other_foothold = _make_foothold(pg_container, project.id, target.id, host="10.0.0.9")

    first = _make_foothold_attack_vector(
        pg_container, foothold.id, project.id, target.id, description="first"
    )
    second = _make_foothold_attack_vector(
        pg_container, foothold.id, project.id, target.id, description="second"
    )
    _make_foothold_attack_vector(
        pg_container, other_foothold.id, project.id, target.id, description="unrelated"
    )

    vectors = pg_container.get_foothold_attack_vectors_for_foothold(foothold.id)

    assert [v.id for v in vectors] == [first.id, second.id]


def test_update_foothold_attack_vector_persists_change_and_bumps_updated_at(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    foothold = _make_foothold(pg_container, project.id, target.id)
    vector = _make_foothold_attack_vector(pg_container, foothold.id, project.id, target.id)
    original_updated_at = vector.updated_at

    vector.result_summary = "tested"
    updated = pg_container.update_foothold_attack_vector(vector)

    assert updated.result_summary == "tested"
    assert updated.updated_at > original_updated_at


def test_duplicate_reachable_foothold_raises_integrity_error_on_the_unique_index(pg_container):
    project = _make_project(pg_container)
    target = _make_target(pg_container, project.id)
    test_session = _make_session(pg_container, project.id, target.id)

    _make_foothold(
        pg_container,
        project.id,
        target.id,
        host="10.0.0.7",
        protocol="ssh",
        username="bob",
        test_session_id=test_session.id,
        reachable=True,
    )

    with pytest.raises(IntegrityError):
        _make_foothold(
            pg_container,
            project.id,
            target.id,
            host="10.0.0.7",
            protocol="ssh",
            username="bob",
            test_session_id=test_session.id,
            reachable=True,
        )
