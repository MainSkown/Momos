"""mark_orphaned_sessions_aborted must also close the agent runs of the
sessions it aborts - otherwise the dashboard keeps reading them as live while
the backend has no task left to stop (real Postgres via pg_container)."""

import uuid

from sqlmodel import Session

from src.schemas.agent_run_scheme import AgentRun, AgentRunState
from src.schemas.project_scheme import Project
from src.schemas.target_scheme import Target
from src.schemas.test_session_scheme import TestSession, TestSessionOutcome


def _make_target(pg_container):
    project = pg_container.add_project(Project(name="proj"))
    target = pg_container.add_target(
        Target(project_id=project.id, name="target", ipv4=None, ipv6=None, description=None, ports=None)
    )
    return project.id, target.id


def _make_session(pg_container, project_id, target_id, outcome) -> uuid.UUID:
    with Session(pg_container.engine) as session:
        test_session = TestSession(
            project_id=project_id,
            target_id=target_id,
            outcome=outcome,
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
        return test_session.id


def _make_run(pg_container, project_id, target_id, session_id, status, role="orchestrator") -> uuid.UUID:
    run = pg_container.add_to_database(
        AgentRun(
            project_id=project_id,
            target_id=target_id,
            session_id=session_id,
            status=status,
            remaining_seconds=0,
            role=role,
        )
    )
    return run.id


def _status_of(pg_container, run_id) -> AgentRunState:
    with Session(pg_container.engine) as session:
        return session.get(AgentRun, run_id).status


def test_running_runs_of_an_orphaned_session_are_marked_failed(pg_container):
    project_id, target_id = _make_target(pg_container)
    session_id = _make_session(pg_container, project_id, target_id, TestSessionOutcome.RUNNING)
    orchestrator_run = _make_run(pg_container, project_id, target_id, session_id, AgentRunState.RUNNING)
    scouting_run = _make_run(
        pg_container, project_id, target_id, session_id, AgentRunState.RUNNING, role="scouting"
    )

    pg_container.mark_orphaned_sessions_aborted()

    assert _status_of(pg_container, orchestrator_run) == AgentRunState.FAILED
    assert _status_of(pg_container, scouting_run) == AgentRunState.FAILED


def test_already_finished_runs_of_an_orphaned_session_keep_their_status(pg_container):
    project_id, target_id = _make_target(pg_container)
    session_id = _make_session(pg_container, project_id, target_id, TestSessionOutcome.RUNNING)
    finished_run = _make_run(
        pg_container, project_id, target_id, session_id, AgentRunState.FINISHED, role="scouting"
    )

    pg_container.mark_orphaned_sessions_aborted()

    assert _status_of(pg_container, finished_run) == AgentRunState.FINISHED


def test_runs_of_a_paused_session_are_left_alone(pg_container):
    project_id, target_id = _make_target(pg_container)
    session_id = _make_session(pg_container, project_id, target_id, TestSessionOutcome.PAUSED)
    paused_run = _make_run(pg_container, project_id, target_id, session_id, AgentRunState.PAUSED)

    pg_container.mark_orphaned_sessions_aborted()

    assert _status_of(pg_container, paused_run) == AgentRunState.PAUSED
