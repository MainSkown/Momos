"""agent_tools/roles/single_agent_vector_tools.py - start_attack_vector/
report_outcome for the Single Agent flow. report_outcome here resolves
"whichever vector is current" with NO attack_vector_id argument (unlike
pentesting_tools' own version, which takes one explicitly) - a silent
wrong-vector resolution would misattribute a result, so that's the one to
get exactly right below."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from src.core.agent import agent_tools
from src.core.agent.agent_tools.roles import single_agent_vector_tools as sa_tools
from src.schemas.attack_vector_scheme import AttackVectorStatus


@pytest.fixture
def ids():
    return {
        "project_id": str(uuid.uuid4()),
        "target_id": str(uuid.uuid4()),
        "agent_run_id": str(uuid.uuid4()),
    }


async def _noop_async(*args, **kwargs):
    return None


def _wire_db(monkeypatch, vector=None, parsing_model_name=None):
    fake_db = MagicMock()
    fake_db.get_attack_vector.return_value = vector
    fake_db.update_attack_vector.side_effect = lambda v: v
    fake_db.add_attack_vector.side_effect = lambda v: v
    monkeypatch.setattr(sa_tools, "db_manager", fake_db)
    monkeypatch.setattr(sa_tools.run_registry, "broadcast_attack_vector", _noop_async)

    # agent_tools._verify_claim_against_evidence (called from report_outcome
    # below once the evidence gate is wired in) reads project settings
    # through agent_tools' OWN db_manager reference - a separate module
    # attribute from sa_tools.db_manager, per this project's "patch the
    # consuming module's own name" rule. parsing_model_name=None keeps it
    # on its deterministic "nothing to check against" early-return path,
    # with no real LLM call.
    fake_settings = MagicMock(parsing_model_name=parsing_model_name)
    fake_agent_tools_db = MagicMock()
    fake_agent_tools_db.get_project_settings.return_value = fake_settings
    monkeypatch.setattr(agent_tools, "db_manager", fake_agent_tools_db)
    return fake_db


def _vector(ids, status=AttackVectorStatus.PENDING):
    return MagicMock(id="v-1", target_id=ids["target_id"], status=status)


class _CurrentVector:
    """Minimal stand-in for the agent's own get/set/clear closures - the
    exact 3 callables start_attack_vector/report_outcome are built with."""

    def __init__(self):
        self.current_id = None
        self.tested = False

    def get(self):
        return self.current_id

    def set(self, value):
        self.current_id = value

    def has_tested(self):
        return self.tested

    def clear_tested(self):
        self.tested = False


# --- start_attack_vector ---


@pytest.mark.asyncio
async def test_start_attack_vector_happy_path_selects_and_clears_tested(monkeypatch, ids):
    vector = _vector(ids)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.tested = True  # should be cleared by a fresh selection
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "v-1"})

    assert "Selected v-1" in result
    fake_db.update_attack_vector.assert_called_once()
    assert fake_db.update_attack_vector.call_args[0][0].status == AttackVectorStatus.TESTING
    assert current.current_id == "v-1"
    assert current.tested is False


@pytest.mark.asyncio
async def test_start_attack_vector_rejected_when_one_already_selected(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch, vector=None)
    current = _CurrentVector()
    current.current_id = "already-selected"
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "v-1"})

    assert "already selected" in result
    fake_db.get_attack_vector.assert_not_called()


@pytest.mark.asyncio
async def test_start_attack_vector_rejected_for_unknown_id(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch, vector=None)
    current = _CurrentVector()
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "nope"})

    assert "not found" in result
    assert current.current_id is None


@pytest.mark.asyncio
async def test_start_attack_vector_rejected_when_not_pending(monkeypatch, ids):
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "v-1"})

    assert "not pending" in result
    assert current.current_id is None


# --- report_outcome: resolving "whichever vector is current" ---


@pytest.mark.asyncio
async def test_report_outcome_resolves_to_the_actual_current_vector(monkeypatch, ids):
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True
    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    result = await tool.ainvoke({"outcome": "vulnerable", "summary": "confirmed", "new_vectors": []})

    assert "Recorded outcome for v-1" in result
    fake_db.get_attack_vector.assert_called_once_with("v-1")
    updated = fake_db.update_attack_vector.call_args[0][0]
    assert updated.status == AttackVectorStatus.TESTED_VULNERABLE
    # Resolved and then cleared - ready for the next vector.
    assert current.current_id is None
    assert current.tested is False


@pytest.mark.asyncio
async def test_report_outcome_errors_cleanly_when_no_vector_is_current(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch, vector=None)
    current = _CurrentVector()  # current_id stays None

    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    result = await tool.ainvoke({"outcome": "vulnerable", "summary": "confirmed", "new_vectors": []})

    assert "No attack vector currently selected" in result
    fake_db.get_attack_vector.assert_not_called()
    fake_db.update_attack_vector.assert_not_called()


@pytest.mark.asyncio
async def test_report_outcome_rejected_without_a_real_action_since_selection(monkeypatch, ids):
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = False  # nothing run since start_attack_vector

    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    result = await tool.ainvoke({"outcome": "vulnerable", "summary": "confirmed", "new_vectors": []})

    assert "haven't actually run anything" in result
    fake_db.update_attack_vector.assert_not_called()
    # The selection itself must survive a rejection - it must still be
    # resolvable once the agent actually runs something.
    assert current.current_id == "v-1"


# --- Evidence-check gate (crawler finding, now fixed) ---


@pytest.mark.asyncio
async def test_report_outcome_rejects_unevidenced_vulnerable_claim(monkeypatch, ids):
    # single_agent_vector_tools.create_report_outcome_tool's own docstring
    # claims "same resolution logic as pentesting_tools" - it previously
    # never called agent_tools._verify_claim_against_evidence at all, so a
    # "vulnerable" outcome with zero real evidence sailed through
    # unchecked. Fixed by wiring in the same gate
    # pentesting_tools.create_report_outcome_tool already uses, via a new
    # get_last_raw_output parameter. Mirrors
    # test_pentesting_tools.py's own already-correct equivalent.
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True

    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
        get_last_raw_output=lambda: None,  # no real tool output to back the claim
    )

    result = await tool.ainvoke(
        {"outcome": "vulnerable", "summary": "pure fabrication, no real evidence", "new_vectors": []}
    )

    assert "No recent real tool output is available" in result
    fake_db.update_attack_vector.assert_not_called()
    # Rejected, not resolved - the selection must still be there to retry.
    assert current.current_id == "v-1"


@pytest.mark.asyncio
async def test_report_outcome_accepts_vulnerable_claim_backed_by_real_evidence(monkeypatch, ids):
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True

    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
        get_last_raw_output=lambda: "230 Login successful.",
    )

    result = await tool.ainvoke(
        {"outcome": "vulnerable", "summary": "anonymous FTP login succeeded", "new_vectors": []}
    )

    assert "Recorded outcome for v-1: vulnerable" in result
    updated = fake_db.update_attack_vector.call_args[0][0]
    assert updated.status == AttackVectorStatus.TESTED_VULNERABLE


@pytest.mark.asyncio
async def test_report_outcome_without_get_last_raw_output_skips_the_evidence_check(
    monkeypatch, ids
):
    # get_last_raw_output is optional (defaults to None) - a caller that
    # doesn't wire it in (the current production call site, until its own
    # owner updates it) keeps building a working tool with the pre-fix
    # behavior, rather than breaking outright or always rejecting.
    vector = _vector(ids, status=AttackVectorStatus.TESTING)
    fake_db = _wire_db(monkeypatch, vector)
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True

    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    result = await tool.ainvoke(
        {"outcome": "vulnerable", "summary": "no evidence source wired in", "new_vectors": []}
    )

    assert "Recorded outcome for v-1: vulnerable" in result
    fake_db.update_attack_vector.assert_called_once()


# --- propose_attack_vector: structured vectors ---

LONG_DESCRIPTION = "nmap -sV output: 21/tcp open ftp vsftpd 2.3.4. " + "x" * 300 + " END-OF-EVIDENCE"


def _proposal(name="vsftpd 2.3.4 backdoor", port=21, description=LONG_DESCRIPTION):
    return {"name": name, "port": port, "description": description}


def _propose_tool(ids, has_tested=lambda: True):
    return sa_tools.create_propose_attack_vector_tool(
        ids["project_id"], ids["target_id"], ids["agent_run_id"], has_tested=has_tested
    )


@pytest.mark.asyncio
async def test_propose_attack_vector_saves_name_port_and_description(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    broadcast = AsyncMock()
    monkeypatch.setattr(sa_tools.run_registry, "broadcast_attack_vector", broadcast)

    await _propose_tool(ids).ainvoke({"vectors": [_proposal()]})

    saved = fake_db.add_attack_vector.call_args.args[0]
    assert (saved.name, saved.port, saved.description) == (
        "vsftpd 2.3.4 backdoor",
        21,
        LONG_DESCRIPTION,
    )
    assert saved.discovered_by_run_id == ids["agent_run_id"]
    broadcast.assert_awaited_once_with(saved)


@pytest.mark.asyncio
async def test_propose_attack_vector_result_lists_ids_with_labels(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)

    result = await _propose_tool(ids).ainvoke(
        {"vectors": [_proposal(), _proposal(name="Weak SSH policy", port=None, description="x")]}
    )

    first_id, second_id = (c.args[0].id for c in fake_db.add_attack_vector.call_args_list)
    assert result == (
        "Recorded 2 attack vector(s):\n"
        f"- {first_id}: vsftpd 2.3.4 backdoor (port 21)\n"
        f"- {second_id}: Weak SSH policy"
    )
    assert LONG_DESCRIPTION not in result


@pytest.mark.asyncio
async def test_propose_attack_vector_collapses_in_batch_duplicates(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)

    result = await _propose_tool(ids).ainvoke(
        {"vectors": [_proposal(), _proposal(name="  VSFTPD 2.3.4 BACKDOOR  ")]}
    )

    fake_db.add_attack_vector.assert_called_once()
    assert "Skipped 1 already-proposed duplicate(s)" in result


@pytest.mark.asyncio
async def test_propose_attack_vector_rejected_before_any_real_tool_call(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)

    result = await _propose_tool(ids, has_tested=lambda: False).ainvoke({"vectors": [_proposal()]})

    assert "haven't actually run anything" in result
    fake_db.add_attack_vector.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_item",
    [
        _proposal(port=70000),
        _proposal(name="   "),
        _proposal(description=""),
    ],
    ids=["port-out-of-range", "blank-name", "empty-description"],
)
async def test_one_invalid_vector_rejects_the_whole_propose_call(monkeypatch, ids, bad_item):
    fake_db = _wire_db(monkeypatch)

    with pytest.raises(ValidationError) as rejected:
        await _propose_tool(ids).ainvoke({"vectors": [_proposal(name="valid one", port=80), bad_item]})

    assert rejected.value.errors()[0]["loc"][0] == "vectors"
    fake_db.add_attack_vector.assert_not_called()


def test_propose_attack_vector_schema_exposes_the_vector_field_descriptions(ids):
    schema = _propose_tool(ids).tool_call_schema.model_json_schema()

    vector_properties = schema["$defs"]["VectorProposal"]["properties"]
    for field in ("name", "port", "description"):
        assert vector_properties[field]["description"]


# --- start_attack_vector: the brief the tester receives ---


def _stored_vector(ids, description=LONG_DESCRIPTION, port=21):
    vector = MagicMock(
        id="v-1",
        target_id=ids["target_id"],
        status=AttackVectorStatus.PENDING,
        port=port,
        description=description,
    )
    vector.name = "vsftpd 2.3.4 backdoor"
    return vector


@pytest.mark.asyncio
async def test_start_attack_vector_returns_name_port_and_full_description(monkeypatch, ids):
    _wire_db(monkeypatch, _stored_vector(ids))
    current = _CurrentVector()
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "v-1"})

    assert result.startswith("Selected v-1")
    assert "Name: vsftpd 2.3.4 backdoor" in result
    assert "Port: 21" in result
    assert LONG_DESCRIPTION in result


@pytest.mark.asyncio
async def test_start_attack_vector_omits_port_line_when_not_tied_to_a_port(monkeypatch, ids):
    _wire_db(monkeypatch, _stored_vector(ids, port=None))
    current = _CurrentVector()
    tool = sa_tools.create_start_attack_vector_tool(
        ids["target_id"], current.get, current.set, current.clear_tested
    )

    result = await tool.ainvoke({"attack_vector_id": "v-1"})

    assert "Name: vsftpd 2.3.4 backdoor" in result
    assert "Port:" not in result


# --- report_outcome: new_vectors are structured ---


@pytest.mark.asyncio
async def test_report_outcome_saves_new_vectors_with_name_port_and_description(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch, _stored_vector(ids))
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True
    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    await tool.ainvoke(
        {
            "outcome": "not_vulnerable",
            "summary": "checked",
            "new_vectors": [_proposal(name="SMB anonymous share", port=445, description="smbclient -L: public")],
        }
    )

    new_vector = fake_db.add_attack_vector.call_args.args[0]
    assert (new_vector.name, new_vector.port, new_vector.description) == (
        "SMB anonymous share",
        445,
        "smbclient -L: public",
    )


@pytest.mark.asyncio
async def test_report_outcome_rejects_invalid_new_vector_before_writing_anything(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch, _stored_vector(ids))
    current = _CurrentVector()
    current.current_id = "v-1"
    current.tested = True
    tool = sa_tools.create_report_outcome_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        current.get,
        current.set,
        current.has_tested,
        current.clear_tested,
    )

    with pytest.raises(ValidationError):
        await tool.ainvoke(
            {
                "outcome": "not_vulnerable",
                "summary": "checked",
                "new_vectors": [_proposal(), _proposal(port=70000)],
            }
        )

    fake_db.update_attack_vector.assert_not_called()
    fake_db.add_attack_vector.assert_not_called()
    assert current.current_id == "v-1"


@pytest.mark.asyncio
async def test_propose_attack_vector_empty_list_rejected(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)

    result = await _propose_tool(ids).ainvoke({"vectors": []})

    assert "cannot be empty" in result
    fake_db.add_attack_vector.assert_not_called()
