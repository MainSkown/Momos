"""agent_tools/roles/orchestrator_tools.py - run_scouting/dispatch_pentest_batch/
request_report, _drain_sub_agent, and the writer/reader ordering hazard
the module's own docstring says roles/common.py's guarded-tools-node must
reject outright. Sub-agents (ScoutingAgent/PentestingAgent/ReportingAgent)
are replaced with lightweight fakes throughout - their OWN internals are
covered by test_scouting_agent.py/test_pentesting_agent.py/
test_reporting_agent.py; this file is about orchestrator_tools' own
dispatch/state-machine/concurrency logic, which needs no Docker/Kali/
pgvector at all (pure DB-state + sub-agent-orchestration glue, per
docs/testing-plan.md)."""

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langgraph.prebuilt import ToolNode

from src.core.agent.roles import common
from src.core.agent.roles.agents import (
    foothold_pentesting_agent,
    foothold_scouting_agent,
    pentesting_agent,
    reporting_agent,
    scouting_agent,
)
from src.core.agent.agent_tools.roles import orchestrator_tools
from src.core.agent.agent_tools.roles.vector_rendering import render_vector_brief
from src.core.kali_integration import kali_registry
from src.schemas.agent_run_scheme import AgentRunState
from src.schemas.attack_vector_scheme import AttackVectorStatus


@pytest.fixture
def ids():
    return {
        "project_id": str(uuid.uuid4()),
        "target_id": str(uuid.uuid4()),
        "orchestrator_run_id": str(uuid.uuid4()),
    }


async def _noop_async(*args, **kwargs):
    return None


class _FakeSubAgent:
    """Stands in for ScoutingAgent/PentestingAgent/ReportingAgent -
    start_agent is an empty async generator (nothing to drain), with
    whatever result attributes the real one would have set by the time
    its run finished."""

    instances = []

    def __init__(self, *args, **kwargs):
        self.finish_summary = "done"
        self.outcome = {"outcome": "vulnerable", "summary": "ok", "new_vectors": []}
        self.created_vulnerability = None
        self.kwargs = kwargs
        self.start_kwargs = None
        _FakeSubAgent.instances.append(self)

    async def start_agent(self, *args, **kwargs):
        self.start_kwargs = kwargs
        return
        yield  # pragma: no cover - makes this an async generator


@pytest.fixture(autouse=True)
def _reset_fake_sub_agent():
    _FakeSubAgent.instances = []
    yield
    _FakeSubAgent.instances = []


def _wire_common_mocks(monkeypatch, ids, project_settings=None):
    fake_db = MagicMock()
    fake_db.get_target.return_value = SimpleNamespace(
        name="t", description=None, ipv4=None, ipv6=None, ports=[]
    )
    fake_db.get_foothold.return_value = SimpleNamespace(
        id="foothold-1", target_id=ids["target_id"], host="10.0.0.5", protocol="ssh",
        username="bob", scouted=False,
    )
    fake_db.get_project_settings.return_value = project_settings or MagicMock(
        scouting_model_name="m",
        base_model_name="m",
        pentesting_model_name="m",
        reporting_model_name="m",
        foothold_scouting_model_name="m",
        foothold_pentesting_model_name="m",
        max_context_window=None,
        max_concurrent_agents=5,
        allow_shell=False,
        allow_install_packages=False,
        enabled_tools=None,
        scouting_starting_prompt="",
        pentesting_starting_prompt="",
        reporting_starting_prompt="",
        foothold_scouting_starting_prompt="",
        foothold_pentesting_starting_prompt="",
        allow_foothold_pentesting=False,
    )
    monkeypatch.setattr(orchestrator_tools, "db_manager", fake_db)

    monkeypatch.setattr(orchestrator_tools.run_registry, "broadcast_attack_vector", _noop_async)
    monkeypatch.setattr(orchestrator_tools.run_registry, "broadcast_foothold", _noop_async)
    monkeypatch.setattr(orchestrator_tools.run_registry, "broadcast_foothold_attack_vector", _noop_async)
    monkeypatch.setattr(
        orchestrator_tools.run_registry, "persist_run_state", AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
    )
    monkeypatch.setattr(
        orchestrator_tools.run_registry,
        "start_sub_run",
        AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
    )
    monkeypatch.setattr(orchestrator_tools.run_registry, "cleanup_sub_run", MagicMock())
    monkeypatch.setattr(orchestrator_tools.run_registry, "acquire_agent_slot", AsyncMock())
    monkeypatch.setattr(orchestrator_tools.run_registry, "release_agent_slot", AsyncMock())
    monkeypatch.setattr(common, "resolve_model_capabilities", AsyncMock(return_value=(None, 2048)))

    monkeypatch.setattr(scouting_agent, "ScoutingAgent", _FakeSubAgent)
    monkeypatch.setattr(pentesting_agent, "PentestingAgent", _FakeSubAgent)
    monkeypatch.setattr(reporting_agent, "ReportingAgent", _FakeSubAgent)
    monkeypatch.setattr(foothold_scouting_agent, "FootholdScoutingAgent", _FakeSubAgent)
    monkeypatch.setattr(foothold_pentesting_agent, "FootholdPentestingAgent", _FakeSubAgent)

    return fake_db


# --- Crawler finding #6: the dispatch/request_report ordering hazard ---
# The module's own docstring says mixing dispatch_pentest_batch/run_scouting
# (writers) with request_report (reader) in one turn is "a genuine ordering
# hazard" meant to be rejected outright by roles/common.py's
# guarded-tools-node - not something orchestrator_tools enforces itself.


@pytest.mark.asyncio
async def test_guarded_tools_node_rejects_dispatch_and_request_report_in_same_turn(
    monkeypatch, ids
):
    fake_db = _wire_common_mocks(monkeypatch, ids)

    tools = [
        orchestrator_tools.create_run_scouting_tool(
            ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False, lambda: None
        ),
        orchestrator_tools.create_dispatch_pentest_batch_tool(
            ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
        ),
        orchestrator_tools.create_request_report_tool(
            ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
        ),
    ]
    tool_node = ToolNode(tools)
    tool_node.ainvoke = AsyncMock(side_effect=AssertionError("tool_node must never run for a rejected turn"))
    guarded = common.make_guarded_tools_node(
        tool_node, orchestrator_tools.WRITER_TOOL_NAMES, orchestrator_tools.READER_TOOL_NAMES
    )

    from langchain_core.messages import AIMessage

    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": orchestrator_tools.DISPATCH_PENTEST_BATCH_TOOL_NAME,
                        "id": "1",
                        "args": {"vector_ids": ["v-1"]},
                    },
                    {
                        "name": orchestrator_tools.REQUEST_REPORT_TOOL_NAME,
                        "id": "2",
                        "args": {"vector_id": "v-1"},
                    },
                ],
            )
        ]
    }

    result = await guarded(state, {})

    # Neither call actually ran - no DB read for either tool's own logic.
    fake_db.get_attack_vector.assert_not_called()
    messages = result["messages"]
    assert len(messages) == 2
    for m in messages:
        assert "Rejected" in m.content


# --- _drain_sub_agent ---


@pytest.mark.asyncio
async def test_drain_sub_agent_persists_interrupt_and_sends_request(monkeypatch, ids):
    sent_messages = []
    monkeypatch.setattr(
        orchestrator_tools.ws_registry, "send_message", AsyncMock(side_effect=lambda m: sent_messages.append(m))
    )
    persist_calls = []
    monkeypatch.setattr(
        orchestrator_tools.run_registry,
        "persist_run_state",
        AsyncMock(side_effect=lambda **kw: persist_calls.append(kw)),
    )

    async def accept(approved):
        pass

    async def events():
        yield {"kind": "interrupt", "accept": accept, "tool_calls": [{"name": "run", "args": {}, "id": "1"}]}

    await orchestrator_tools._drain_sub_agent(
        events(),
        project_id=ids["project_id"],
        target_id=ids["target_id"],
        agent_run_id="run-1",
        role="pentesting",
    )

    assert orchestrator_tools.run_registry.pending_interrupts["run-1"] is accept
    assert persist_calls[0]["status"] == AgentRunState.INTERRUPTED
    assert len(sent_messages) == 1
    assert sent_messages[0].agent_run_id == "run-1"

    orchestrator_tools.run_registry.pending_interrupts.pop("run-1", None)
    orchestrator_tools.run_registry.pending_interrupt_tool_calls.pop("run-1", None)


@pytest.mark.asyncio
async def test_drain_sub_agent_context_usage_sent_but_not_persisted(monkeypatch, ids):
    sent_messages = []
    monkeypatch.setattr(
        orchestrator_tools.ws_registry, "send_message", AsyncMock(side_effect=lambda m: sent_messages.append(m))
    )
    persist_and_broadcast = AsyncMock()
    monkeypatch.setattr(orchestrator_tools.run_registry, "persist_and_broadcast", persist_and_broadcast)

    async def events():
        yield {"kind": "context_usage", "used_tokens": 10, "context_window": 2048}

    await orchestrator_tools._drain_sub_agent(
        events(),
        project_id=ids["project_id"],
        target_id=ids["target_id"],
        agent_run_id="run-1",
        role="pentesting",
    )

    assert len(sent_messages) == 1
    persist_and_broadcast.assert_not_called()


@pytest.mark.asyncio
async def test_drain_sub_agent_persists_real_messages(monkeypatch, ids):
    from langchain_core.messages import AIMessage

    persisted = []
    monkeypatch.setattr(
        orchestrator_tools.run_registry,
        "persist_and_broadcast",
        AsyncMock(side_effect=lambda **kw: persisted.append(kw)),
    )

    async def events():
        yield AIMessage(content="thinking about it", tool_calls=[])

    await orchestrator_tools._drain_sub_agent(
        events(),
        project_id=ids["project_id"],
        target_id=ids["target_id"],
        agent_run_id="run-1",
        role="pentesting",
    )

    assert len(persisted) == 1
    assert persisted[0]["agent_run_id"] == "run-1"
    assert persisted[0]["role"] == "pentesting"


# --- dispatch_pentest_batch: duplicate vector id in one call (fixed) ---


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_duplicate_id_runs_the_sub_agent_once(monkeypatch, ids):
    # role-tools-modules.md's finding: the same vector id passed twice in
    # one call used to have both coroutines read PENDING before either
    # wrote TESTING, so the pentest ran twice on one vector. Fixed by
    # deduping vector_ids (dict.fromkeys, order-preserving) before
    # dispatching - confirmed here with a fake get_attack_vector that
    # would return a FRESH "still pending" vector on every call (what both
    # concurrent reads would have seen pre-fix), showing only one sub-agent
    # is ever constructed for the id now.
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.side_effect = lambda vid: MagicMock(
        id=vid, target_id=ids["target_id"], status=AttackVectorStatus.PENDING, description="d"
    )
    fake_db.update_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )

    result = await tool.ainvoke({"vector_ids": ["dup-vector", "dup-vector"]})

    # Exactly one sub-agent construction for the deduped id.
    assert len(_FakeSubAgent.instances) == 1
    assert orchestrator_tools.run_registry.start_sub_run.await_count == 1
    # And exactly one result line, not two.
    assert result.count("dup-vector") == 1


# --- dispatch_pentest_batch: slot leak if persist_run_state raises (fixed) ---


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_releases_slot_even_if_persist_run_state_raises(
    monkeypatch, ids
):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        id="v-1", target_id=ids["target_id"], status=AttackVectorStatus.PENDING, description="d"
    )
    fake_db.update_attack_vector.side_effect = lambda v: v

    monkeypatch.setattr(
        orchestrator_tools.run_registry, "persist_run_state", AsyncMock(side_effect=RuntimeError("db down"))
    )

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )

    # persist_run_state's failure is logged and swallowed inside the
    # finally block, not left to propagate - the tool call completes
    # normally.
    result = await tool.ainvoke({"vector_ids": ["v-1"]})

    # acquire ran, and - the fix - release_agent_slot ran too, even though
    # persist_run_state raised in the same finally block. No slot leak.
    orchestrator_tools.run_registry.acquire_agent_slot.assert_awaited_once()
    orchestrator_tools.run_registry.release_agent_slot.assert_awaited_once()
    assert "v-1" in result


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_closes_kali_sessions_for_the_sub_run(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = _pending_vector("v-1", ids["target_id"])
    fake_db.update_attack_vector.side_effect = lambda v: v

    run_id = uuid.uuid4()
    monkeypatch.setattr(
        orchestrator_tools.run_registry, "start_sub_run", AsyncMock(return_value=MagicMock(id=run_id))
    )
    fake_manager = MagicMock()
    fake_manager.close_sessions_for_run = AsyncMock()
    monkeypatch.setattr(
        kali_registry, "get_manager_if_exists", AsyncMock(return_value=fake_manager)
    )

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await tool.ainvoke({"vector_ids": ["v-1"]})

    fake_manager.close_sessions_for_run.assert_awaited_once_with(ids["target_id"], str(run_id))


# --- request_report: each guard checked in order ---


@pytest.mark.asyncio
async def test_request_report_not_found_or_wrong_target(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = None
    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "missing"})
    assert "not found" in result


@pytest.mark.asyncio
async def test_request_report_rejects_wrong_status(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.PENDING,
        linked_vulnerability_id=None,
        assigned_run_id=str(uuid.uuid4()),
    )
    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "v-1"})
    assert "not tested_vulnerable" in result


@pytest.mark.asyncio
async def test_request_report_rejects_already_reported(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.TESTED_VULNERABLE,
        linked_vulnerability_id=str(uuid.uuid4()),
        assigned_run_id=str(uuid.uuid4()),
    )
    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "v-1"})
    assert "already reported" in result


@pytest.mark.asyncio
async def test_request_report_rejects_no_assigned_run(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.TESTED_VULNERABLE,
        linked_vulnerability_id=None,
        assigned_run_id=None,
    )
    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "v-1"})
    assert "no assigned pentesting run" in result


@pytest.mark.asyncio
async def test_request_report_status_mismatch_takes_precedence_over_existing_link(monkeypatch, ids):
    # A vector that is BOTH the wrong status AND already linked must be
    # rejected for the status reason, not silently treated as reported.
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.PENDING,
        linked_vulnerability_id=str(uuid.uuid4()),
        assigned_run_id=str(uuid.uuid4()),
    )
    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "v-1"})
    assert "not tested_vulnerable" in result


@pytest.mark.asyncio
async def test_request_report_closes_kali_sessions_for_the_sub_run(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.TESTED_VULNERABLE,
        linked_vulnerability_id=None,
        assigned_run_id=str(uuid.uuid4()),
    )
    fake_db.get_agent_logs_for_run.return_value = []
    fake_db.update_attack_vector.side_effect = lambda v: v

    run_id = uuid.uuid4()
    monkeypatch.setattr(
        orchestrator_tools.run_registry, "start_sub_run", AsyncMock(return_value=MagicMock(id=run_id))
    )
    fake_manager = MagicMock()
    fake_manager.close_sessions_for_run = AsyncMock()
    monkeypatch.setattr(
        kali_registry, "get_manager_if_exists", AsyncMock(return_value=fake_manager)
    )

    tool = orchestrator_tools.create_request_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    await tool.ainvoke({"vector_id": "v-1"})

    fake_manager.close_sessions_for_run.assert_awaited_once_with(ids["target_id"], str(run_id))


# --- run_scouting: model fallback and pending-count summary ---


@pytest.mark.asyncio
async def test_run_scouting_falls_back_to_base_model_when_scouting_model_unset(monkeypatch, ids):
    settings = MagicMock(
        scouting_model_name="",
        base_model_name="base-model",
        max_context_window=None,
        allow_shell=False,
        allow_install_packages=False,
        enabled_tools=None,
        scouting_starting_prompt="",
    )
    fake_db = _wire_common_mocks(monkeypatch, ids, project_settings=settings)
    fake_db.get_attack_vectors_for_target.return_value = []

    tool = orchestrator_tools.create_run_scouting_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False, lambda: None
    )
    await tool.ainvoke({})

    # The fake agent doesn't record its own constructor kwargs, so assert
    # via resolve_model_capabilities's own recorded call instead.
    called_model = common.resolve_model_capabilities.await_args.args[0]
    assert called_model == "base-model"


@pytest.mark.asyncio
async def test_run_scouting_reports_total_pending_count_after_run(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vectors_for_target.return_value = [
        MagicMock(status=AttackVectorStatus.PENDING),
        MagicMock(status=AttackVectorStatus.PENDING),
        MagicMock(status=AttackVectorStatus.TESTING),
    ]

    on_scouting_done = MagicMock()
    tool = orchestrator_tools.create_run_scouting_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False, on_scouting_done
    )
    result = await tool.ainvoke({})

    on_scouting_done.assert_called_once()
    assert "2 attack vector(s) now pending" in result


# --- S3: sub-agent Kali sessions must be closed on exit, same as
# agent_service.py's own _run_agent cleanup (close_sessions_for_run, scoped
# to just this sub-run's own agent_run_id - never close_sessions_for_target,
# which would tear down a sibling sub-run's sessions on the same target). ---


@pytest.mark.asyncio
async def test_run_scouting_closes_kali_sessions_for_its_own_run(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vectors_for_target.return_value = []

    run_id = uuid.uuid4()
    monkeypatch.setattr(
        orchestrator_tools.run_registry, "start_sub_run", AsyncMock(return_value=MagicMock(id=run_id))
    )
    fake_manager = MagicMock()
    fake_manager.close_sessions_for_run = AsyncMock()
    monkeypatch.setattr(
        kali_registry, "get_manager_if_exists", AsyncMock(return_value=fake_manager)
    )

    tool = orchestrator_tools.create_run_scouting_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False, lambda: None
    )
    await tool.ainvoke({})

    fake_manager.close_sessions_for_run.assert_awaited_once_with(ids["target_id"], str(run_id))


# --- _resolve_effective_tool_groups: the pure helper C2 extracted out of
# run_one - no db_manager/run_registry mocking needed, since narrowing/
# clamping/union is now independent of any dispatch I/O. ---


def test_resolve_effective_tool_groups_defaults_to_project_ceiling_when_nothing_requested():
    vector = SimpleNamespace(extra_tool_groups=None)
    effective_ids, note = orchestrator_tools._resolve_effective_tool_groups(
        vector, None, {"ftp", "sqlmap"}, frozenset({"ftp", "sqlmap", "metasploit"})
    )
    assert effective_ids == {"ftp", "sqlmap"}
    assert note == ""


def test_resolve_effective_tool_groups_narrowing_is_a_ceiling_not_an_expansion():
    # Requesting a group the project doesn't enable must drop it, never add
    # it - this is the test to break-and-watch-go-red per CLAUDE.md 2.1.
    vector = SimpleNamespace(extra_tool_groups=None)
    effective_ids, note = orchestrator_tools._resolve_effective_tool_groups(
        vector,
        ["ftp", "metasploit"],
        {"ftp"},
        frozenset({"ftp", "sqlmap", "metasploit"}),
    )
    assert effective_ids == {"ftp"}
    assert "metasploit" not in effective_ids
    assert "metasploit" in note
    assert "ignored" in note


def test_resolve_effective_tool_groups_unknown_id_returns_none_and_the_bad_id():
    vector = SimpleNamespace(extra_tool_groups=None)
    effective_ids, note = orchestrator_tools._resolve_effective_tool_groups(
        vector, ["not-a-real-id"], {"ftp"}, frozenset({"ftp", "sqlmap"})
    )
    assert effective_ids is None
    assert note == "not-a-real-id"


def test_resolve_effective_tool_groups_unions_with_vector_extra_tool_groups():
    # vector.extra_tool_groups (request_tool_access's own grant) is the
    # only way to exceed project_default_ids - narrowing must not erase it.
    vector = SimpleNamespace(extra_tool_groups=["metasploit"])
    effective_ids, note = orchestrator_tools._resolve_effective_tool_groups(
        vector, ["ftp"], {"ftp", "sqlmap"}, frozenset({"ftp", "sqlmap", "metasploit"})
    )
    assert effective_ids == {"ftp", "metasploit"}
    assert "metasploit" in note
    assert "approved extra tool group" in note


# --- dispatch_pentest_batch: tool_groups narrowing is a ceiling, never an
# expansion path - B2's actual enforcement mechanism (see
# orchestrator_tools.py's module docstring and _project_enabled_group_ids). ---


def _pending_vector(vector_id, target_id, extra_tool_groups=None):
    return MagicMock(
        id=vector_id,
        target_id=target_id,
        status=AttackVectorStatus.PENDING,
        description="d",
        extra_tool_groups=extra_tool_groups,
    )


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_tool_groups_narrows_below_project_default(monkeypatch, ids):
    # Project allows every default-enabled group (enabled_tools=None), but
    # this one vector is narrowed down to just "ftp" via tool_groups.
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = _pending_vector("v-1", ids["target_id"])
    fake_db.update_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await tool.ainvoke({"vector_ids": ["v-1"], "tool_groups": {"v-1": ["ftp"]}})

    assert len(_FakeSubAgent.instances) == 1
    assert _FakeSubAgent.instances[0].kwargs["enabled_tools"] == ["ftp"]


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_tool_groups_never_expands_past_project_default(
    monkeypatch, ids
):
    # The project's own enabled_tools is explicitly just "ftp" - asking for
    # "metasploit" too via tool_groups must NOT add it. This is the test to
    # break-and-watch-go-red per CLAUDE.md 2.1.
    settings = MagicMock(
        scouting_model_name="m",
        base_model_name="m",
        pentesting_model_name="m",
        reporting_model_name="m",
        max_context_window=None,
        max_concurrent_agents=5,
        allow_shell=False,
        allow_install_packages=False,
        enabled_tools=["ftp"],
        scouting_starting_prompt="",
        pentesting_starting_prompt="",
        reporting_starting_prompt="",
    )
    fake_db = _wire_common_mocks(monkeypatch, ids, project_settings=settings)
    fake_db.get_attack_vector.return_value = _pending_vector("v-1", ids["target_id"])
    fake_db.update_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    result = await tool.ainvoke(
        {"vector_ids": ["v-1"], "tool_groups": {"v-1": ["ftp", "metasploit"]}}
    )

    assert _FakeSubAgent.instances[0].kwargs["enabled_tools"] == ["ftp"]
    assert "metasploit" not in _FakeSubAgent.instances[0].kwargs["enabled_tools"]
    # The drop is surfaced to the orchestrator, not swallowed silently.
    assert "metasploit" in result
    assert "ignored" in result


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_unknown_group_id_rejects_only_that_vector(monkeypatch, ids):
    target_id = ids["target_id"]
    vectors = {
        "v-1": _pending_vector("v-1", target_id),
        "v-2": _pending_vector("v-2", target_id),
    }
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.side_effect = lambda vid: vectors[vid]
    fake_db.update_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    result = await tool.ainvoke(
        {"vector_ids": ["v-1", "v-2"], "tool_groups": {"v-1": ["not-a-real-id"]}}
    )

    v1_line = next(line for line in result.splitlines() if line.startswith("v-1"))
    v2_line = next(line for line in result.splitlines() if line.startswith("v-2"))
    assert "not-a-real-id" in v1_line
    assert "rejected" in v1_line

    # Only one sub-agent was ever constructed, and it's v-2's - the bad id
    # for v-1 never spawned anything, and v-1's rejection didn't cancel or
    # otherwise affect v-2 running concurrently under asyncio.gather.
    assert len(_FakeSubAgent.instances) == 1
    assert _FakeSubAgent.instances[0].kwargs["attack_vector_id"] == "v-2"
    assert "v-2" in v2_line


# --- request_tool_access: the only expansion path, always human-gated ---


@pytest.mark.asyncio
async def test_request_tool_access_approves_and_dispatch_later_picks_it_up(monkeypatch, ids):
    target_id = ids["target_id"]
    vector = _pending_vector("v-1", target_id)
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = vector
    fake_db.update_attack_vector.side_effect = lambda v: v

    access_tool = orchestrator_tools.create_request_tool_access_tool(
        ids["project_id"], ids["target_id"]
    )
    approval_result = await access_tool.ainvoke(
        {"vector_id": "v-1", "tool_group": "metasploit", "reason": "needs msf exploit"}
    )

    assert "Approved" in approval_result
    fake_db.update_attack_vector.assert_called_once()
    persisted_vector = fake_db.update_attack_vector.call_args.args[0]
    assert persisted_vector.extra_tool_groups == ["metasploit"]

    # Simulate the persisted state: the same vector object now carries the
    # approved group, same as a fresh get_attack_vector would return after
    # a real commit. The project's own enabled_tools never changed.
    vector.extra_tool_groups = ["metasploit"]

    dispatch_tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await dispatch_tool.ainvoke({"vector_ids": ["v-1"]})

    assert "metasploit" in _FakeSubAgent.instances[0].kwargs["enabled_tools"]


@pytest.mark.asyncio
async def test_request_tool_access_already_available_is_a_no_op(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_attack_vector.return_value = _pending_vector("v-1", ids["target_id"])

    access_tool = orchestrator_tools.create_request_tool_access_tool(
        ids["project_id"], ids["target_id"]
    )
    # "ftp" is already default_enabled for a project with enabled_tools=None.
    result = await access_tool.ainvoke(
        {"vector_id": "v-1", "tool_group": "ftp", "reason": "just in case"}
    )

    assert "already available" in result
    fake_db.update_attack_vector.assert_not_called()


@pytest.mark.asyncio
async def test_request_tool_access_rejects_unknown_group(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)

    access_tool = orchestrator_tools.create_request_tool_access_tool(
        ids["project_id"], ids["target_id"]
    )
    result = await access_tool.ainvoke(
        {"vector_id": "v-1", "tool_group": "not-a-real-id", "reason": "because"}
    )

    assert "not a known tool group" in result
    fake_db.get_attack_vector.assert_not_called()
    fake_db.update_attack_vector.assert_not_called()


def test_request_tool_access_is_always_interrupt_gated():
    assert (
        orchestrator_tools.REQUEST_TOOL_ACCESS_TOOL_NAME
        in orchestrator_tools.ALWAYS_INTERRUPT_TOOL_NAMES
    )


def test_build_orchestrator_agent_tools_returns_six_tools_when_foothold_pentesting_disabled(ids):
    from src.core.agent.agent_tools.builders import build_orchestrator_agent_tools

    tools = build_orchestrator_agent_tools(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False, lambda: None
    )

    assert len(tools) == 6
    tool_names = {t.name for t in tools}
    assert orchestrator_tools.REQUEST_TOOL_ACCESS_TOOL_NAME in tool_names


# --- O1: foothold pipeline tools wired into build_orchestrator_agent_tools ---


def test_dispatch_foothold_pentest_batch_absent_when_allow_foothold_pentesting_false(ids):
    from src.core.agent.agent_tools.builders import build_orchestrator_agent_tools

    tools = build_orchestrator_agent_tools(
        ids["project_id"],
        ids["target_id"],
        ids["orchestrator_run_id"],
        False,
        lambda: None,
        allow_foothold_pentesting=False,
    )

    tool_names = {t.name for t in tools}
    assert orchestrator_tools.DISPATCH_FOOTHOLD_PENTEST_BATCH_TOOL_NAME not in tool_names


def test_dispatch_foothold_pentest_batch_present_when_allow_foothold_pentesting_true(ids):
    from src.core.agent.agent_tools.builders import build_orchestrator_agent_tools

    tools = build_orchestrator_agent_tools(
        ids["project_id"],
        ids["target_id"],
        ids["orchestrator_run_id"],
        False,
        lambda: None,
        allow_foothold_pentesting=True,
    )

    tool_names = {t.name for t in tools}
    assert orchestrator_tools.DISPATCH_FOOTHOLD_PENTEST_BATCH_TOOL_NAME in tool_names


@pytest.mark.parametrize("allow_foothold_pentesting", [False, True])
def test_run_foothold_scouting_and_request_foothold_report_always_present(
    ids, allow_foothold_pentesting
):
    from src.core.agent.agent_tools.builders import build_orchestrator_agent_tools

    tools = build_orchestrator_agent_tools(
        ids["project_id"],
        ids["target_id"],
        ids["orchestrator_run_id"],
        False,
        lambda: None,
        allow_foothold_pentesting=allow_foothold_pentesting,
    )

    tool_names = {t.name for t in tools}
    assert orchestrator_tools.RUN_FOOTHOLD_SCOUTING_TOOL_NAME in tool_names
    assert orchestrator_tools.REQUEST_FOOTHOLD_REPORT_TOOL_NAME in tool_names


def _pending_foothold_vector(vector_id, target_id, foothold_id="foothold-1"):
    return MagicMock(
        id=vector_id,
        foothold_id=foothold_id,
        target_id=target_id,
        status=AttackVectorStatus.PENDING,
        description="d",
    )


@pytest.mark.asyncio
async def test_run_foothold_scouting_sets_scouted_and_broadcasts(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    foothold = SimpleNamespace(
        id="foothold-1",
        target_id=ids["target_id"],
        scouted=False,
        host="10.0.0.5",
        protocol="ssh",
        username="bob",
    )
    fake_db.get_foothold.return_value = foothold
    fake_db.update_foothold.side_effect = lambda f: f
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = []

    broadcasted = []
    monkeypatch.setattr(
        orchestrator_tools.run_registry,
        "broadcast_foothold",
        AsyncMock(side_effect=lambda f: broadcasted.append(f)),
    )

    tool = orchestrator_tools.create_run_foothold_scouting_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    result = await tool.ainvoke({"foothold_id": "foothold-1"})

    assert foothold.scouted is True
    assert len(broadcasted) == 1
    assert broadcasted[0] is foothold
    assert "Foothold scouting finished" in result


@pytest.mark.asyncio
async def test_run_foothold_scouting_not_found_or_wrong_target(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_foothold.return_value = None

    tool = orchestrator_tools.create_run_foothold_scouting_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    result = await tool.ainvoke({"foothold_id": "missing"})
    assert "not found" in result


# --- request_foothold_report ---


@pytest.mark.asyncio
async def test_request_foothold_report_resolves_assigned_run_transcript(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    assigned_run_id = str(uuid.uuid4())
    vector = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.TESTED_VULNERABLE,
        linked_vulnerability_id=None,
        assigned_run_id=assigned_run_id,
    )
    fake_db.get_foothold_attack_vector.return_value = vector
    fake_db.update_foothold_attack_vector.side_effect = lambda v: v
    logs_sentinel = [MagicMock()]
    fake_db.get_agent_logs_for_run.return_value = logs_sentinel

    fake_vulnerability = MagicMock(id=uuid.uuid4(), name="Weak sudo rule", cvss4_score=7.5)

    class _FakeReportingAgentWithVulnerability(_FakeSubAgent):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.created_vulnerability = fake_vulnerability

    monkeypatch.setattr(reporting_agent, "ReportingAgent", _FakeReportingAgentWithVulnerability)

    tool = orchestrator_tools.create_request_foothold_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "fv-1"})

    fake_db.get_agent_logs_for_run.assert_called_once_with(assigned_run_id)
    assert "recorded vulnerability" in result
    assert vector.linked_vulnerability_id == fake_vulnerability.id


@pytest.mark.asyncio
async def test_request_foothold_report_rejects_wrong_status(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_foothold_attack_vector.return_value = MagicMock(
        target_id=ids["target_id"],
        status=AttackVectorStatus.PENDING,
        linked_vulnerability_id=None,
        assigned_run_id=str(uuid.uuid4()),
    )
    tool = orchestrator_tools.create_request_foothold_report_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"]
    )
    result = await tool.ainvoke({"vector_id": "fv-1"})
    assert "not tested_vulnerable" in result


@pytest.mark.asyncio
async def test_dispatch_foothold_pentest_batch_success_returns_outcome_summary(monkeypatch, ids):
    # A real end-to-end success path - not just the finally block's own
    # persist_run_state call like the wipe-on-omission test below - so a
    # failure anywhere in run_one's try block (e.g. the prompt-rendering
    # call, which was once an unconfigured mock attribute away from a
    # TypeError swallowed silently into `error`) actually fails this test
    # rather than passing unnoticed because only the finally block was
    # asserted on.
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_foothold_attack_vector.return_value = _pending_foothold_vector(
        "fv-1", ids["target_id"]
    )
    fake_db.update_foothold_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_foothold_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    result = await tool.ainvoke({"vector_ids": ["fv-1"]})

    assert "fv-1" in result
    assert "ok" in result  # _FakeSubAgent.outcome's own summary
    assert "failed" not in result.lower()
    assert len(_FakeSubAgent.instances) == 1


# --- H2's wipe-on-omission trap: dispatch_foothold_pentest_batch must
# thread foothold_attack_vector_id (not attack_vector_id, and not omit it)
# into every start_sub_run/persist_run_state/_drain_sub_agent call it makes
# for its own sub-run, or a later persist_run_state call for the same
# AgentRun row (e.g. on an interrupt) would silently wipe it back to None -
# see orchestrator_tools.py's own _drain_sub_agent docstring. ---


@pytest.mark.asyncio
async def test_dispatch_foothold_pentest_batch_threads_foothold_attack_vector_id_through_finally(
    monkeypatch, ids
):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    fake_db.get_foothold_attack_vector.return_value = _pending_foothold_vector(
        "fv-1", ids["target_id"]
    )
    fake_db.update_foothold_attack_vector.side_effect = lambda v: v

    persist_calls = []
    monkeypatch.setattr(
        orchestrator_tools.run_registry,
        "persist_run_state",
        AsyncMock(side_effect=lambda **kw: persist_calls.append(kw) or MagicMock(id=uuid.uuid4())),
    )

    tool = orchestrator_tools.create_dispatch_foothold_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await tool.ainvoke({"vector_ids": ["fv-1"]})

    # The tool's own `finally` block calls persist_run_state with
    # status=FINISHED for this sub-run - that call must carry
    # foothold_attack_vector_id="fv-1", not None and not attack_vector_id.
    finished_calls = [c for c in persist_calls if c.get("status") == AgentRunState.FINISHED]
    assert len(finished_calls) == 1
    assert finished_calls[0]["foothold_attack_vector_id"] == "fv-1"
    assert finished_calls[0].get("attack_vector_id") is None


# --- Hand-off: the assigned agent gets the full brief, not just the description ---


def _detailed_vector(vector, name="vsftpd backdoor", port=21, description="x" * 2000):
    vector.name = name
    vector.port = port
    vector.description = description
    return vector


def _settings_with_prompt_templates(fake_db):
    fake_db.get_project_settings.return_value.pentesting_starting_prompt = "{{attack_vector}}"
    fake_db.get_project_settings.return_value.foothold_pentesting_starting_prompt = (
        "{{foothold_attack_vector}}"
    )


@pytest.mark.asyncio
async def test_dispatch_pentest_batch_hands_the_full_brief_to_the_agent_and_prompt(monkeypatch, ids):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    _settings_with_prompt_templates(fake_db)
    vector = _detailed_vector(_pending_vector("v-1", ids["target_id"]))
    fake_db.get_attack_vector.return_value = vector
    fake_db.update_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await tool.ainvoke({"vector_ids": ["v-1"]})

    brief = render_vector_brief(vector)
    agent = _FakeSubAgent.instances[0]
    assert agent.kwargs["attack_vector_brief"] == brief
    assert agent.start_kwargs["start_prompt"] == brief
    assert "Port: 21" in brief and "x" * 2000 in brief


@pytest.mark.asyncio
async def test_dispatch_foothold_pentest_batch_hands_the_full_brief_to_the_agent_and_prompt(
    monkeypatch, ids
):
    fake_db = _wire_common_mocks(monkeypatch, ids)
    _settings_with_prompt_templates(fake_db)
    vector = _detailed_vector(
        _pending_foothold_vector("fv-1", ids["target_id"]), name="sudo misconfig", port=None
    )
    fake_db.get_foothold_attack_vector.return_value = vector
    fake_db.update_foothold_attack_vector.side_effect = lambda v: v

    tool = orchestrator_tools.create_dispatch_foothold_pentest_batch_tool(
        ids["project_id"], ids["target_id"], ids["orchestrator_run_id"], False
    )
    await tool.ainvoke({"vector_ids": ["fv-1"]})

    brief = render_vector_brief(vector)
    agent = _FakeSubAgent.instances[0]
    assert agent.kwargs["foothold_attack_vector_brief"] == brief
    assert agent.start_kwargs["start_prompt"] == brief
    assert "Name: sudo misconfig" in brief and "Port:" not in brief
