"""roles/agents/foothold_scouting_agent.py.

Builds a real FootholdScoutingAgent (ChatOllama patched out - same
testability-blocker as test_scouting_agent.py: it's constructed directly
inside changeModel, with no factory seam) backed by a real langgraph
MemorySaver, and drives start_agent's own reconnect step directly - the
one property this whole subtask exists to guarantee: a Foothold whose
reconnect fails must end the run with an unreachable summary WITHOUT ever
reaching the model.
"""

import shlex
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from src.core.agent.agent_tools.roles import foothold_scouting_tools
from src.core.agent.roles.agents import foothold_scouting_agent as fs_mod


def _make_agent(monkeypatch):
    fake_llm = MagicMock()
    fake_tools_llm = MagicMock()
    fake_tools_llm.ainvoke = AsyncMock()
    fake_llm.bind_tools.return_value = fake_tools_llm
    monkeypatch.setattr(fs_mod, "ChatOllama", MagicMock(return_value=fake_llm))

    agent = fs_mod.FootholdScoutingAgent(
        model_name="test-model",
        checkpointer=MemorySaver(),
        project_id=str(uuid.uuid4()),
        target_id=str(uuid.uuid4()),
        agent_run_id=str(uuid.uuid4()),
        foothold_id=str(uuid.uuid4()),
    )
    return agent


def _fake_foothold(**overrides):
    foothold = MagicMock()
    foothold.id = overrides.get("id", uuid.uuid4())
    foothold.host = overrides.get("host", "10.0.0.5")
    foothold.username = overrides.get("username", "bob")
    foothold.password_encrypted = overrides.get("password_encrypted", b"cipher")
    foothold.reachable = True
    foothold.unreachable_reason = None
    return foothold


async def _drain(agen):
    return [event async for event in agen]


# --- The core property: reconnect failure never reaches the model ---


@pytest.mark.asyncio
async def test_reconnect_failure_ends_run_without_ever_calling_the_model(monkeypatch):
    agent = _make_agent(monkeypatch)

    foothold = _fake_foothold()
    fake_db = MagicMock()
    fake_db.get_foothold.return_value = foothold
    fake_db.update_foothold.side_effect = lambda f: f
    monkeypatch.setattr(fs_mod, "db_manager", fake_db)

    monkeypatch.setattr(
        fs_mod.encryption_service, "decrypt_secret", MagicMock(return_value="s3cret")
    )

    fake_manager = MagicMock()
    fake_manager.open_session = AsyncMock(side_effect=RuntimeError("ssh: connection refused"))
    monkeypatch.setattr(fs_mod.kali_registry, "get_manager", AsyncMock(return_value=fake_manager))

    fake_broadcast = AsyncMock()
    monkeypatch.setattr(fs_mod.run_registry, "broadcast_foothold", fake_broadcast)

    events = await _drain(
        agent.start_agent(
            start_prompt="go", thread_id="t-fail", should_interrupt=True, stop_event=None
        )
    )

    # Zero events - _drain_sub_agent (the real consumer, orchestrator_tools.py)
    # happily iterates zero times over an async generator, so nothing
    # synthetic needs to be yielded here.
    assert events == []

    assert agent.finish_summary is not None
    assert "unreachable" in agent.finish_summary.lower()
    assert "connection refused" in agent.finish_summary

    assert foothold.reachable is False
    assert foothold.unreachable_reason and "connection refused" in foothold.unreachable_reason
    fake_db.update_foothold.assert_called_once_with(foothold)
    fake_broadcast.assert_awaited_once_with(foothold)

    # The one assertion this test exists to make: the model is NEVER
    # reached on a reconnect failure.
    agent.llm_with_tools.ainvoke.assert_not_called()


@pytest.mark.asyncio
async def test_reconnect_failure_with_missing_foothold_row_still_ends_run_cleanly(monkeypatch):
    agent = _make_agent(monkeypatch)

    fake_db = MagicMock()
    fake_db.get_foothold.return_value = None
    monkeypatch.setattr(fs_mod, "db_manager", fake_db)

    events = await _drain(
        agent.start_agent(
            start_prompt="go", thread_id="t-missing", should_interrupt=True, stop_event=None
        )
    )

    assert events == []
    assert agent.finish_summary is not None
    assert "unreachable" in agent.finish_summary.lower()
    fake_db.update_foothold.assert_not_called()
    agent.llm_with_tools.ainvoke.assert_not_called()


# --- Reconnect success builds the exact expected ssh command ---


@pytest.mark.asyncio
async def test_reconnect_success_builds_expected_ssh_command(monkeypatch):
    agent = _make_agent(monkeypatch)

    foothold = _fake_foothold(host="10.0.0.9", username="ali'ce")
    fake_db = MagicMock()
    fake_db.get_foothold.return_value = foothold
    monkeypatch.setattr(fs_mod, "db_manager", fake_db)

    monkeypatch.setattr(
        fs_mod.encryption_service, "decrypt_secret", MagicMock(return_value="p@ss w0rd")
    )

    fake_manager = MagicMock()
    fake_manager.open_session = AsyncMock(return_value=None)
    monkeypatch.setattr(fs_mod.kali_registry, "get_manager", AsyncMock(return_value=fake_manager))

    async def fake_run_graph_loop(*args, **kwargs):
        return
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(fs_mod.common, "run_graph_loop", fake_run_graph_loop)

    await _drain(
        agent.start_agent(
            start_prompt="go", thread_id="t-success", should_interrupt=True, stop_event=None
        )
    )

    fake_manager.open_session.assert_awaited_once()
    call_args = fake_manager.open_session.call_args.args
    assert call_args[0] == agent.target_id
    assert call_args[1] == agent.agent_run_id
    assert call_args[2] == "foothold"

    quoted_username = shlex.quote("ali'ce")
    expected_command = (
        f"sshpass -p {shlex.quote('p@ss w0rd')} ssh -o StrictHostKeyChecking=no "
        f"-o ConnectTimeout=10 {quoted_username}@10.0.0.9"
    )
    assert call_args[3] == expected_command
    assert agent.finish_summary is None


# --- A resumed run skips the reconnect attempt entirely ---


@pytest.mark.asyncio
async def test_resumed_run_skips_reconnect(monkeypatch):
    agent = _make_agent(monkeypatch)

    fake_db = MagicMock()
    monkeypatch.setattr(fs_mod, "db_manager", fake_db)

    fake_get_manager = AsyncMock()
    monkeypatch.setattr(fs_mod.kali_registry, "get_manager", fake_get_manager)

    # Pre-seed the checkpoint so aget_state returns non-empty values - the
    # real "this is a resume, not a fresh start" condition start_agent
    # branches on.
    config = {"configurable": {"thread_id": "t-resume"}}
    await agent.app.aupdate_state(
        config,
        {
            "messages": [AIMessage(content="ok", tool_calls=[])],
            "proposed_vectors": ["already found"],
            "finish_summary": None,
        },
        as_node="agent",
    )

    async def fake_run_graph_loop(*args, **kwargs):
        return
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(fs_mod.common, "run_graph_loop", fake_run_graph_loop)

    await _drain(
        agent.start_agent(
            start_prompt="go", thread_id="t-resume", should_interrupt=True, stop_event=None
        )
    )

    fake_db.get_foothold.assert_not_called()
    fake_get_manager.assert_not_called()
    assert agent._proposed_vector_history == {"already found"}


# --- Proposed-vector dedup: a vector is a name+port label, not free text ---

FOOTHOLD_SUID = {
    "name": "world-writable SUID backup script",
    "port": None,
    "description": "find / -perm -4000: /usr/local/bin/backup.sh mode 4777. Test writing to it for root escalation.",
}


def _propose_tool_for(agent, monkeypatch):
    fake_db = MagicMock()
    fake_db.add_foothold_attack_vector.side_effect = lambda v: v
    monkeypatch.setattr(foothold_scouting_tools, "db_manager", fake_db)
    monkeypatch.setattr(
        foothold_scouting_tools.run_registry, "broadcast_foothold_attack_vector", AsyncMock()
    )
    agent._mark_tested()
    tool = next(
        t for t in agent.tools if t.name == foothold_scouting_tools.PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME
    )
    return tool, fake_db


@pytest.mark.asyncio
async def test_propose_foothold_vector_populates_the_dedup_buffer_with_labels(monkeypatch):
    agent = _make_agent(monkeypatch)
    propose_tool, _ = _propose_tool_for(agent, monkeypatch)

    result = await propose_tool.ainvoke({"vectors": [FOOTHOLD_SUID]})

    assert "Recorded 1 attack vector" in result
    assert agent._pending_proposed_vectors == ["world-writable SUID backup script"]


@pytest.mark.asyncio
async def test_duplicate_is_still_rejected_after_the_buffer_was_drained_by_a_turn(monkeypatch):
    agent = _make_agent(monkeypatch)
    agent.llm_with_tools.ainvoke = AsyncMock(return_value=AIMessage(content="ok", tool_calls=[]))
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)
    await propose_tool.ainvoke({"vectors": [FOOTHOLD_SUID]})

    update = await agent._call_model(
        {"messages": [], "proposed_vectors": []}
    )
    second = await propose_tool.ainvoke({"vectors": [{**FOOTHOLD_SUID, "name": "WORLD-WRITABLE suid backup script"}]})

    assert update["proposed_vectors"] == ["world-writable SUID backup script"]
    assert "Skipped 1 already-proposed duplicate" in second
    assert fake_db.add_foothold_attack_vector.call_count == 1


@pytest.mark.asyncio
async def test_same_name_on_another_port_is_proposed_as_new(monkeypatch):
    agent = _make_agent(monkeypatch)
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)

    await propose_tool.ainvoke({"vectors": [{**FOOTHOLD_SUID, "port": 80}]})
    result = await propose_tool.ainvoke({"vectors": [{**FOOTHOLD_SUID, "port": 8080}]})

    assert "Recorded 1 attack vector" in result
    assert fake_db.add_foothold_attack_vector.call_count == 2
    assert agent._pending_proposed_vectors == [
        "world-writable SUID backup script (port 80)",
        "world-writable SUID backup script (port 8080)",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "checkpointed_entry",
    ["world-writable suid backup script - find / -perm -4000 output", "world-writable SUID backup script"],
    ids=["old-format-description", "label"],
)
async def test_resumed_run_loads_checkpointed_entries_without_error(monkeypatch, checkpointed_entry):
    agent = _make_agent(monkeypatch)
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)
    config = {"configurable": {"thread_id": "t-resume-vectors"}}
    await agent.app.aupdate_state(
        config,
        {
            "messages": [AIMessage(content="ok", tool_calls=[])],
            "proposed_vectors": [checkpointed_entry],
            "finish_summary": None,
        },
        as_node="agent",
    )

    async def fake_run_graph_loop(*args, **kwargs):
        return
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(fs_mod.common, "run_graph_loop", fake_run_graph_loop)
    await _drain(
        agent.start_agent(
            start_prompt="go", thread_id="t-resume-vectors", should_interrupt=True, stop_event=None
        )
    )

    result = await propose_tool.ainvoke({"vectors": [FOOTHOLD_SUID]})

    if checkpointed_entry == "world-writable SUID backup script":
        assert "Skipped 1 already-proposed duplicate" in result
        fake_db.add_foothold_attack_vector.assert_not_called()
    else:
        assert "Recorded 1 attack vector" in result
