"""roles/agents/orchestrator_agent.py - the pipeline's outer loop. _is_done
and _render_context_message both read the live AttackVector board via
db_manager (module-level import, patched per-module per conftest.py's
project-wide rule), never from checkpointed state."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from langgraph.checkpoint.memory import MemorySaver

from src.core.agent.agent_tools.roles.vector_rendering import BOARD_DESCRIPTION_MAX_CHARS
from src.core.agent.roles.agents import orchestrator_agent as orch_mod
from src.schemas.attack_vector_scheme import AttackVectorStatus


def _vector(status, linked=None, description="desc", vid=None, name="vec name", port=None):
    vector = MagicMock(
        id=vid or str(uuid.uuid4()),
        status=status,
        linked_vulnerability_id=linked,
        port=port,
        description=description,
    )
    vector.name = name
    return vector


def _foothold(
    reachable=True,
    scouted=True,
    unreachable_reason=None,
    host="10.0.0.5",
    protocol="ssh",
    username="deploy",
    fid=None,
):
    return MagicMock(
        id=fid or str(uuid.uuid4()),
        host=host,
        protocol=protocol,
        username=username,
        reachable=reachable,
        scouted=scouted,
        unreachable_reason=unreachable_reason,
    )


def _make_agent(monkeypatch, allow_foothold_pentesting: bool = False):
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = MagicMock()
    monkeypatch.setattr(orch_mod, "ChatOllama", MagicMock(return_value=fake_llm))

    fake_db = MagicMock()
    fake_db.get_footholds_for_target.return_value = []
    monkeypatch.setattr(orch_mod, "db_manager", fake_db)

    agent = orch_mod.OrchestratorAgent(
        model_name="test-model",
        checkpointer=MemorySaver(),
        project_id=str(uuid.uuid4()),
        target_id=str(uuid.uuid4()),
        agent_run_id=str(uuid.uuid4()),
        allow_foothold_pentesting=allow_foothold_pentesting,
    )
    return agent, fake_db


# --- _is_done ---


def test_is_done_false_before_scouting_has_ever_run(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    assert agent._is_done() is False
    # Must not even need to read the board - scouting_done gates first.
    fake_db.get_attack_vectors_for_target.assert_not_called()


def test_is_done_false_with_a_pending_vector(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = [_vector(AttackVectorStatus.PENDING)]
    assert agent._is_done() is False


def test_is_done_false_with_a_lingering_testing_vector(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = [_vector(AttackVectorStatus.TESTING)]
    assert agent._is_done() is False


def test_is_done_false_when_vulnerable_vector_not_yet_reported(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = [
        _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=None)
    ]
    assert agent._is_done() is False


def test_is_done_true_once_every_vulnerable_vector_is_reported(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = [
        _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=str(uuid.uuid4())),
        _vector(AttackVectorStatus.TESTED_NOT_VULNERABLE),
        _vector(AttackVectorStatus.INCONCLUSIVE),
    ]
    assert agent._is_done() is True


def test_is_done_true_on_empty_board_once_scouting_ran(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    assert agent._is_done() is True


# --- _is_done: Foothold conditions (only matter when allow_foothold_pentesting=True) ---


@pytest.mark.parametrize("allow_foothold_pentesting", [True, False])
def test_is_done_unreachable_foothold_never_blocks(monkeypatch, allow_foothold_pentesting):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=allow_foothold_pentesting)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [
        _foothold(reachable=False, scouted=False, unreachable_reason="connection refused")
    ]
    assert agent._is_done() is True
    fake_db.get_foothold_attack_vectors_for_foothold.assert_not_called()


def test_is_done_reachable_unscouted_foothold_blocks_when_toggle_on(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=False)]
    assert agent._is_done() is False


def test_is_done_reachable_unscouted_foothold_does_not_block_when_toggle_off(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=False)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=False)]
    assert agent._is_done() is True


def test_is_done_pending_foothold_vector_blocks_when_toggle_on(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True)]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [_vector(AttackVectorStatus.PENDING)]
    assert agent._is_done() is False


def test_is_done_pending_foothold_vector_does_not_block_when_toggle_off(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=False)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True)]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [_vector(AttackVectorStatus.PENDING)]
    assert agent._is_done() is True


def test_is_done_unreported_vulnerable_foothold_vector_blocks_when_toggle_on(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True)]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=None)
    ]
    assert agent._is_done() is False


def test_is_done_unreported_vulnerable_foothold_vector_does_not_block_when_toggle_off(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=False)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True)]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=None)
    ]
    assert agent._is_done() is True


def test_is_done_true_with_clean_foothold_board_and_toggle_on(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [
        _foothold(reachable=False, scouted=False, unreachable_reason="refused", fid="f-unreachable"),
        _foothold(reachable=True, scouted=True, fid="f-clean"),
    ]

    def vectors_for_foothold(foothold_id):
        if foothold_id == "f-clean":
            return [
                _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=str(uuid.uuid4())),
                _vector(AttackVectorStatus.TESTED_NOT_VULNERABLE),
            ]
        raise AssertionError("should not be queried for the unreachable foothold")

    fake_db.get_foothold_attack_vectors_for_foothold.side_effect = vectors_for_foothold
    assert agent._is_done() is True


# --- _render_context_message ---


def test_render_context_message_empty_board(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    message = agent._render_context_message({"messages": []})
    assert "(empty - nothing proposed yet)" in message.content


def test_render_context_message_prompts_for_scouting_first(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    message = agent._render_context_message({"messages": []})
    assert "Call run_scouting() first" in message.content
    assert "dispatch_pentest_batch" not in message.content


def test_render_context_message_after_scouting_shows_dispatch_instruction(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    fake_db.get_attack_vectors_for_target.return_value = []
    message = agent._render_context_message({"messages": []})
    assert "dispatch_pentest_batch" in message.content
    assert "Call run_scouting() first" not in message.content


def test_render_context_message_tags_reported_vectors(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    reported = _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=str(uuid.uuid4()), vid="v1")
    unreported = _vector(AttackVectorStatus.PENDING, vid="v2")
    fake_db.get_attack_vectors_for_target.return_value = [reported, unreported]

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    reported_line = next(l for l in lines if "v1" in l)
    unreported_line = next(l for l in lines if "v2" in l)
    assert "[reported]" in reported_line
    assert "[reported]" not in unreported_line


def test_render_context_message_board_shows_name_port_and_truncated_description(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    agent._mark_scouting_done()
    long_description = "e" * 2000
    fake_db.get_attack_vectors_for_target.return_value = [
        _vector(
            AttackVectorStatus.PENDING,
            vid="v1",
            name="vsftpd backdoor",
            port=21,
            description=long_description,
        )
    ]

    message = agent._render_context_message({"messages": []})

    vector_line = next(l for l in message.content.splitlines() if "v1" in l)
    assert "v1: vsftpd backdoor (port 21)" in vector_line
    assert long_description not in message.content
    assert vector_line.endswith("e" * BOARD_DESCRIPTION_MAX_CHARS + "…")


# --- _render_context_message: Footholds section ---


def test_render_context_message_footholds_none_discovered(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = []

    message = agent._render_context_message({"messages": []})

    assert "### Footholds (live)" in message.content
    assert "(none discovered yet)" in message.content


def test_render_context_message_foothold_reachable_scouted_fields(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [
        _foothold(reachable=True, scouted=True, host="10.0.0.9", protocol="ssh", username="bob", fid="f1")
    ]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = []

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    foothold_line = next(l for l in lines if "f1" in l)
    assert "bob@10.0.0.9" in foothold_line
    assert "(ssh)" in foothold_line
    assert "reachable" in foothold_line
    assert "UNREACHABLE" not in foothold_line
    assert "scouted" in foothold_line
    assert "not yet scouted" not in foothold_line


def test_render_context_message_foothold_unreachable_shows_reason(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [
        _foothold(reachable=False, scouted=False, unreachable_reason="connection timed out", fid="f2")
    ]

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    foothold_line = next(l for l in lines if "f2" in l)
    assert "UNREACHABLE (connection timed out)" in foothold_line
    assert "not yet scouted" in foothold_line


def test_render_context_message_pending_foothold_vector_note_when_toggle_off(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=False)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True, fid="f3")]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.PENDING, vid="fv1")
    ]

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    vector_line = next(l for l in lines if "fv1" in l)
    assert "cannot dispatch" in vector_line


def test_render_context_message_pending_foothold_vector_no_note_when_toggle_on(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True, fid="f4")]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.PENDING, vid="fv2")
    ]

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    vector_line = next(l for l in lines if "fv2" in l)
    assert "cannot dispatch" not in vector_line


@pytest.mark.parametrize("allow_foothold_pentesting", [True, False])
def test_render_context_message_non_pending_foothold_vector_never_gets_note(
    monkeypatch, allow_foothold_pentesting
):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=allow_foothold_pentesting)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True, fid="f5")]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.TESTED_VULNERABLE, linked=None, vid="fv3")
    ]

    message = agent._render_context_message({"messages": []})

    lines = message.content.splitlines()
    vector_line = next(l for l in lines if "fv3" in l)
    assert "cannot dispatch" not in vector_line


def test_render_context_message_foothold_vector_line_shows_name_and_truncated_description(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch, allow_foothold_pentesting=True)
    fake_db.get_attack_vectors_for_target.return_value = []
    fake_db.get_footholds_for_target.return_value = [_foothold(reachable=True, scouted=True, fid="f6")]
    fake_db.get_foothold_attack_vectors_for_foothold.return_value = [
        _vector(AttackVectorStatus.PENDING, vid="fv4", name="sudo misconfig", description="s" * 2000)
    ]

    message = agent._render_context_message({"messages": []})

    vector_line = next(l for l in message.content.splitlines() if "fv4" in l)
    assert "fv4: sudo misconfig — " + "s" * BOARD_DESCRIPTION_MAX_CHARS + "…" in vector_line
    assert "s" * 2000 not in message.content


# --- start_agent wires check_done_mid_turn=False (the orchestrator's own
# documented exception to run_graph_loop's default - the key contract
# that lets it see a dispatch_pentest_batch/run_scouting result and react
# to it, e.g. call request_report, within the SAME astream() call) ---


@pytest.mark.asyncio
async def test_start_agent_passes_check_done_mid_turn_false(monkeypatch):
    agent, fake_db = _make_agent(monkeypatch)
    fake_db.get_attack_vectors_for_target.return_value = []

    captured = {}

    async def fake_run_graph_loop(*args, **kwargs):
        captured["check_done_mid_turn"] = kwargs.get("check_done_mid_turn")
        captured["requires_interrupt"] = args[6]
        return
        yield  # pragma: no cover

    monkeypatch.setattr(orch_mod.common, "run_graph_loop", fake_run_graph_loop)

    stop_event = AsyncMock()
    async for _ in agent.start_agent(start_prompt="go", thread_id="t1", stop_event=stop_event):
        pass

    assert captured["check_done_mid_turn"] is False
    # run_scouting/dispatch_pentest_batch/request_report never need human
    # approval at the orchestrator's own level (each sub-agent surfaces
    # its own interrupt independently).
    assert captured["requires_interrupt"]({"run_scouting", "request_report"}) is False
    # request_tool_access is the one orchestrator tool that always must
    # (orchestrator_tools.ALWAYS_INTERRUPT_TOOL_NAMES) - this is the gate
    # the whole request_tool_access feature depends on actually firing.
    assert captured["requires_interrupt"]({"request_tool_access"}) is True


class TestOllamaConnectionWiring:
    """B1 fix: changeModel must read ollama_manager.base_url/.headers (set
    by OllamaManager.reconfigure - see O4/O5) instead of hardcoding
    settings.ollama_url, same as agent.py's Agent already does (see
    test_agent_core.py's own TestOllamaConnectionWiring). A Local
    connection (ollama_manager.headers == {}) must build ChatOllama with no
    client_kwargs at all, byte-for-byte identical to before this existed."""

    def _build(self, monkeypatch, base_url, headers):
        fake_manager = MagicMock()
        fake_manager.base_url = base_url
        fake_manager.headers = headers
        monkeypatch.setattr(orch_mod, "ollama_manager", fake_manager)

        fake_llm = MagicMock()
        fake_llm.bind_tools.return_value = MagicMock()
        chat_ollama_mock = MagicMock(return_value=fake_llm)
        monkeypatch.setattr(orch_mod, "ChatOllama", chat_ollama_mock)

        fake_db = MagicMock()
        monkeypatch.setattr(orch_mod, "db_manager", fake_db)

        orch_mod.OrchestratorAgent(
            model_name="test-model",
            checkpointer=MemorySaver(),
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            agent_run_id=str(uuid.uuid4()),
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
