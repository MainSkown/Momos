"""roles/agents/scouting_agent.py.

Builds a real ScoutingAgent (ChatOllama patched out - see
role-agents-graphs.md's testability-blockers section: it's constructed
directly inside changeModel, with no factory seam, so tests must patch the
name in this module) backed by a real langgraph MemorySaver, and drives it
through its own real tool factories against a fake db_manager - never
against the pure dict/logic in isolation, so these actually exercise the
production wiring, not a reimplementation of it.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from src.core.agent.roles.agents import scouting_agent as scouting_mod
from src.core.agent.agent_tools.roles import scouting_tools


def _make_agent(monkeypatch, allow_shell=False):
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = MagicMock()
    monkeypatch.setattr(scouting_mod, "ChatOllama", MagicMock(return_value=fake_llm))

    agent = scouting_mod.ScoutingAgent(
        model_name="test-model",
        checkpointer=MemorySaver(),
        project_id=str(uuid.uuid4()),
        target_id=str(uuid.uuid4()),
        agent_run_id=str(uuid.uuid4()),
        allow_shell=allow_shell,
    )
    return agent


# --- Dead dedup-code fix confirmation (crawler finding #2) ---
#
# role-agents-graphs.md / role-tools-modules.md both claimed
# _pending_proposed_vectors was dead: nothing in build_scouting_agent_tools
# called back into it, so the "already proposed - don't repeat" block in
# _render_context_message never had anything to show. Fixed by rebuilding
# propose_attack_vector (in __init__) wired to
# ScoutingAgent._register_proposed_vector. Proven here by going through the
# REAL propose_attack_vector tool (not poking the private buffer directly)
# and showing it now gets written, and that a repeat name is deduped.


FTP_BACKDOOR = {
    "name": "vsftpd 2.3.4 backdoor",
    "port": 21,
    "description": "nmap -sV -p21: vsftpd 2.3.4. Test the smiley-face backdoor.",
}


def _propose_tool_for(agent, monkeypatch):
    fake_db = MagicMock()
    fake_db.add_attack_vector.side_effect = lambda v: v
    monkeypatch.setattr(scouting_tools, "db_manager", fake_db)
    monkeypatch.setattr(scouting_tools.run_registry, "broadcast_attack_vector", AsyncMock())
    agent._mark_tested()  # has_tested() must be True for the tool to accept anything
    tool = next(t for t in agent.tools if t.name == scouting_tools.PROPOSE_ATTACK_VECTOR_TOOL_NAME)
    return tool, fake_db


@pytest.mark.asyncio
async def test_propose_attack_vector_populates_the_dedup_buffer_with_labels(monkeypatch):
    agent = _make_agent(monkeypatch)
    propose_tool, _ = _propose_tool_for(agent, monkeypatch)

    result = await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})

    assert "Recorded 1 attack vector" in result
    # The buffer _call_model drains into ScoutingState.proposed_vectors - the
    # "don't repeat these" context block renders it.
    assert agent._pending_proposed_vectors == ["vsftpd 2.3.4 backdoor (port 21)"]


@pytest.mark.asyncio
async def test_propose_attack_vector_rejects_an_already_proposed_duplicate(monkeypatch):
    agent = _make_agent(monkeypatch)
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)

    first = await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})
    assert "Recorded 1 attack vector" in first

    second = await propose_tool.ainvoke({"vectors": [{**FTP_BACKDOOR, "name": "VSFTPD 2.3.4 Backdoor"}]})

    assert "Skipped 1 already-proposed duplicate" in second
    assert fake_db.add_attack_vector.call_count == 1
    assert agent._pending_proposed_vectors == ["vsftpd 2.3.4 backdoor (port 21)"]


@pytest.mark.asyncio
async def test_duplicate_is_still_rejected_after_the_buffer_was_drained_by_a_turn(monkeypatch):
    agent = _make_agent(monkeypatch)
    agent.llm_with_tools.ainvoke = AsyncMock(return_value=AIMessage(content="ok", tool_calls=[]))
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)
    await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})

    update = await agent._call_model(
        {"messages": [], "target_scope": {}, "enumeration": {}, "proposed_vectors": []}
    )
    second = await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})

    assert update["proposed_vectors"] == ["vsftpd 2.3.4 backdoor (port 21)"]
    assert "Skipped 1 already-proposed duplicate" in second
    assert fake_db.add_attack_vector.call_count == 1


@pytest.mark.asyncio
async def test_same_name_on_another_port_is_proposed_as_new(monkeypatch):
    agent = _make_agent(monkeypatch)
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)

    await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})
    result = await propose_tool.ainvoke({"vectors": [{**FTP_BACKDOOR, "port": 2121}]})

    assert "Recorded 1 attack vector" in result
    assert fake_db.add_attack_vector.call_count == 2
    assert agent._pending_proposed_vectors == [
        "vsftpd 2.3.4 backdoor (port 21)",
        "vsftpd 2.3.4 backdoor (port 2121)",
    ]


def test_context_message_lists_proposed_vector_labels(monkeypatch):
    agent = _make_agent(monkeypatch)

    message = agent._render_context_message(
        {
            "messages": [],
            "target_scope": {},
            "enumeration": {},
            "proposed_vectors": ["vsftpd 2.3.4 backdoor (port 21)"],
        }
    )

    assert "Attack vectors already proposed - don't repeat these:\n- vsftpd 2.3.4 backdoor (port 21)" in (
        message.content
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "checkpointed_entry",
    ["vsftpd 2.3.4 on port 21 - check backdoor", "vsftpd 2.3.4 backdoor (port 21)"],
    ids=["old-format-description", "label"],
)
async def test_resumed_run_loads_checkpointed_entries_without_error(monkeypatch, checkpointed_entry):
    agent = _make_agent(monkeypatch)
    propose_tool, fake_db = _propose_tool_for(agent, monkeypatch)
    config = {"configurable": {"thread_id": "t-resume"}}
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

    monkeypatch.setattr(scouting_mod.common, "run_graph_loop", fake_run_graph_loop)
    async for _ in agent.start_agent(
        target=None, start_prompt="go", thread_id="t-resume", should_interrupt=True, stop_event=None
    ):
        pass

    result = await propose_tool.ainvoke({"vectors": [FTP_BACKDOOR]})

    if checkpointed_entry == "vsftpd 2.3.4 backdoor (port 21)":
        assert "Skipped 1 already-proposed duplicate" in result
        fake_db.add_attack_vector.assert_not_called()
    else:
        assert "Recorded 1 attack vector" in result


# --- Enumeration merge logic (pure-ish, via the real _record_enumeration) ---


@pytest.mark.asyncio
async def test_enumeration_merge_keeps_earlier_value_when_later_fact_is_blank(monkeypatch):
    # The real merge (in _call_model) combines the PERSISTED state's
    # enumeration from earlier turns with this turn's freshly-recorded
    # _pending_enumeration - exercised here through the real method, not a
    # reimplementation of its merge expression.
    agent = _make_agent(monkeypatch)
    agent.llm_with_tools.ainvoke = AsyncMock(return_value=AIMessage(content="ok", tool_calls=[]))
    agent._pending_enumeration = {"80": {"service": "", "version": ""}}

    state = {
        "messages": [],
        "target_scope": {},
        "enumeration": {"80": {"service": "http", "version": "1.0"}},
        "proposed_vectors": [],
    }
    result = await agent._call_model(state)

    # A later blank value must not erase the earlier real one.
    assert result["enumeration"]["80"] == {"service": "http", "version": "1.0"}


@pytest.mark.asyncio
async def test_enumeration_merge_overrides_with_non_empty_later_value(monkeypatch):
    agent = _make_agent(monkeypatch)
    agent.llm_with_tools.ainvoke = AsyncMock(return_value=AIMessage(content="ok", tool_calls=[]))
    agent._pending_enumeration = {"80": {"version": "2.0"}}

    state = {
        "messages": [],
        "target_scope": {},
        "enumeration": {"80": {"service": "http", "version": "1.0"}},
        "proposed_vectors": [],
    }
    result = await agent._call_model(state)

    assert result["enumeration"]["80"] == {"service": "http", "version": "2.0"}


# --- requires_interrupt branches (captured straight out of start_agent) ---


@pytest.mark.asyncio
async def test_requires_interrupt_branches(monkeypatch):
    agent = _make_agent(monkeypatch, allow_shell=False)

    captured = {}

    async def fake_run_graph_loop(*args, **kwargs):
        # requires_interrupt is run_graph_loop's 7th positional parameter
        # (app, thread_id, input_data, stop_event, context_window, is_done,
        # requires_interrupt, ...) - scouting_agent.py calls it positionally.
        captured["requires_interrupt"] = args[6]
        return
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(scouting_mod.common, "run_graph_loop", fake_run_graph_loop)

    target = SimpleNamespace(name="t", description=None, ipv4=None, ipv6=None, ports=[])
    async for _ in agent.start_agent(
        target=target,
        start_prompt="go",
        thread_id="t1",
        should_interrupt=True,
        stop_event=None,
    ):
        pass

    requires_interrupt = captured["requires_interrupt"]
    writer = next(iter(scouting_tools.WRITER_TOOL_NAMES))
    reader = scouting_tools.PROPOSE_ATTACK_VECTOR_TOOL_NAME
    always = next(iter(scouting_tools.ALWAYS_INTERRUPT_TOOL_NAMES))

    # Writer + reader in the same turn: False - the race guard rejects the
    # whole turn before an interrupt decision would even matter.
    assert requires_interrupt({writer, reader}) is False
    # Writer only, should_interrupt=True (passed above): True.
    assert requires_interrupt({writer}) is True
    # An ALWAYS_INTERRUPT tool always interrupts, even alone.
    assert requires_interrupt({always}) is True
    # Reader only: never needs approval.
    assert requires_interrupt({reader}) is False


class TestOllamaConnectionWiring:
    """B1 fix: changeModel must read ollama_manager.base_url/.headers
    instead of hardcoding settings.ollama_url, same as agent.py's Agent
    (see test_agent_core.py's own TestOllamaConnectionWiring). A Local
    connection (ollama_manager.headers == {}) must build ChatOllama with no
    client_kwargs at all."""

    def _build(self, monkeypatch, base_url, headers):
        fake_manager = MagicMock()
        fake_manager.base_url = base_url
        fake_manager.headers = headers
        monkeypatch.setattr(scouting_mod, "ollama_manager", fake_manager)

        fake_llm = MagicMock()
        fake_llm.bind_tools.return_value = MagicMock()
        chat_ollama_mock = MagicMock(return_value=fake_llm)
        monkeypatch.setattr(scouting_mod, "ChatOllama", chat_ollama_mock)

        scouting_mod.ScoutingAgent(
            model_name="test-model",
            checkpointer=MemorySaver(),
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            agent_run_id=str(uuid.uuid4()),
            allow_shell=False,
        )
        return chat_ollama_mock

    def test_changeModel_omits_client_kwargs_when_headers_empty(self, monkeypatch):
        chat_ollama_mock = self._build(monkeypatch, "http://localhost:11434", {})

        assert "client_kwargs" not in chat_ollama_mock.call_args.kwargs
        assert chat_ollama_mock.call_args.kwargs["base_url"] == "http://localhost:11434"

    def test_changeModel_passes_headers_through_client_kwargs_when_present(self, monkeypatch):
        chat_ollama_mock = self._build(
            monkeypatch, "http://remote-host:11434", {"Authorization": "Bearer abc"}
        )

        assert chat_ollama_mock.call_args.kwargs["client_kwargs"] == {
            "headers": {"Authorization": "Bearer abc"}
        }
        assert chat_ollama_mock.call_args.kwargs["base_url"] == "http://remote-host:11434"
