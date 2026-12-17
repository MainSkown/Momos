"""agent_tools/roles/scouting_tools.py - propose_attack_vector/finish_scouting."""

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from src.core.agent import agent_tools
from src.core.agent.agent_tools.roles import scouting_tools


@pytest.fixture
def ids():
    return {
        "project_id": str(uuid.uuid4()),
        "target_id": str(uuid.uuid4()),
        "agent_run_id": str(uuid.uuid4()),
    }


async def _noop_async(*args, **kwargs):
    return None


def _wire_db(monkeypatch):
    fake_db = MagicMock()
    fake_db.add_attack_vector.side_effect = lambda v: v
    monkeypatch.setattr(scouting_tools, "db_manager", fake_db)
    monkeypatch.setattr(scouting_tools.run_registry, "broadcast_attack_vector", _noop_async)
    return fake_db


def _vector(name="vsftpd 2.3.4 backdoor", port=21, description="nmap -sV: 21/tcp vsftpd 2.3.4. Test the smiley backdoor."):
    return {"name": name, "port": port, "description": description}


def _tool(ids, has_tested=lambda: True, register_proposed=None):
    return scouting_tools.create_propose_attack_vector_tool(
        ids["project_id"],
        ids["target_id"],
        ids["agent_run_id"],
        has_tested=has_tested,
        register_proposed=register_proposed,
    )


@pytest.mark.asyncio
async def test_propose_attack_vector_rejected_before_any_real_tool_call(monkeypatch, ids):
    # Crawler finding #4: propose_attack_vector is gated on has_tested() -
    # calling it before a single real tool call happened this run must be
    # rejected outright, and must never touch the DB.
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids, has_tested=lambda: False)

    result = await tool.ainvoke({"vectors": [_vector()]})

    assert "haven't actually run anything" in result
    fake_db.add_attack_vector.assert_not_called()


@pytest.mark.asyncio
async def test_propose_attack_vector_saves_name_port_and_description(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    broadcast = AsyncMock()
    monkeypatch.setattr(scouting_tools.run_registry, "broadcast_attack_vector", broadcast)
    tool = _tool(ids)

    result = await tool.ainvoke({"vectors": [_vector()]})

    saved = fake_db.add_attack_vector.call_args.args[0]
    assert (saved.name, saved.port, saved.description) == (
        "vsftpd 2.3.4 backdoor",
        21,
        "nmap -sV: 21/tcp vsftpd 2.3.4. Test the smiley backdoor.",
    )
    assert saved.discovered_by_run_id == ids["agent_run_id"]
    broadcast.assert_awaited_once_with(saved)
    assert "Recorded 1 attack vector(s):\n- vsftpd 2.3.4 backdoor (port 21)" in result


@pytest.mark.asyncio
async def test_propose_attack_vector_port_is_optional(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids)

    result = await tool.ainvoke(
        {"vectors": [{"name": "Weak SSH policy", "description": "sshd_config allows root login"}]}
    )

    assert fake_db.add_attack_vector.call_args.args[0].port is None
    assert "- Weak SSH policy\n" in result + "\n"


@pytest.mark.asyncio
async def test_propose_attack_vector_empty_list_rejected(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids)

    result = await tool.ainvoke({"vectors": []})

    assert "cannot be empty" in result
    fake_db.add_attack_vector.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_item",
    [_vector(port=70000), _vector(name="   "), _vector(description="")],
    ids=["port-out-of-range", "blank-name", "empty-description"],
)
async def test_one_invalid_vector_rejects_the_whole_call(monkeypatch, ids, bad_item):
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids)

    with pytest.raises(ValidationError):
        await tool.ainvoke({"vectors": [_vector(name="valid one", port=80), bad_item]})

    fake_db.add_attack_vector.assert_not_called()


def test_tool_schema_exposes_the_vector_field_descriptions(ids):
    schema = _tool(ids).tool_call_schema.model_json_schema()

    vector_properties = schema["$defs"]["VectorProposal"]["properties"]
    for field in ("name", "port", "description"):
        assert vector_properties[field]["description"]


def test_tool_docstring_tells_the_model_to_record_observed_evidence_and_next_steps(ids):
    description = _tool(ids).description

    assert "command" in description
    assert "test next" in description


@pytest.mark.asyncio
async def test_propose_attack_vector_without_register_proposed_never_dedupes_across_calls(monkeypatch, ids):
    # register_proposed is optional - a direct caller that doesn't pass it
    # keeps the no-cross-call-dedup behavior.
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids)

    await tool.ainvoke({"vectors": [_vector()]})
    result = await tool.ainvoke({"vectors": [_vector()]})

    assert "Recorded 1 attack vector" in result
    assert fake_db.add_attack_vector.call_count == 2


@pytest.mark.asyncio
async def test_duplicate_within_one_batch_is_skipped_even_without_register_proposed(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids)

    result = await tool.ainvoke({"vectors": [_vector(name="FTP backdoor"), _vector(name="ftp BACKDOOR")]})

    assert fake_db.add_attack_vector.call_count == 1
    assert "Skipped 1 already-proposed duplicate" in result


def _recording_register():
    seen = set()

    def register_proposed(proposal) -> bool:
        key = (proposal.name.casefold(), proposal.port)
        if key in seen:
            return False
        seen.add(key)
        return True

    return register_proposed


@pytest.mark.asyncio
async def test_same_name_and_port_in_any_case_is_a_duplicate_and_not_saved_or_broadcast(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    broadcast = AsyncMock()
    monkeypatch.setattr(scouting_tools.run_registry, "broadcast_attack_vector", broadcast)
    tool = _tool(ids, register_proposed=_recording_register())

    first = await tool.ainvoke({"vectors": [_vector(name="vsftpd backdoor", port=21)]})
    second = await tool.ainvoke({"vectors": [_vector(name="VSFTPD Backdoor", port=21)]})

    assert "Recorded 1 attack vector" in first
    assert "Recorded" not in second
    assert "Skipped 1 already-proposed duplicate(s):\n- VSFTPD Backdoor (port 21)" in second
    fake_db.add_attack_vector.assert_called_once()
    broadcast.assert_awaited_once()


@pytest.mark.asyncio
async def test_same_name_on_a_different_port_is_not_a_duplicate(monkeypatch, ids):
    fake_db = _wire_db(monkeypatch)
    tool = _tool(ids, register_proposed=_recording_register())

    await tool.ainvoke({"vectors": [_vector(name="Anonymous login", port=21)]})
    result = await tool.ainvoke({"vectors": [_vector(name="Anonymous login", port=2121)]})

    assert "Recorded 1 attack vector" in result
    assert "Skipped" not in result
    assert fake_db.add_attack_vector.call_count == 2


@pytest.mark.asyncio
async def test_finish_scouting_calls_on_finish_exactly_once():
    calls = []
    tool = scouting_tools.create_finish_scouting_tool(on_finish=lambda s: calls.append(s))

    result = await tool.ainvoke({"summary": "enumerated everything"})

    assert calls == ["enumerated everything"]
    assert "Ending the run now" in result


def test_scouting_allowed_pentest_tool_names_is_exact_set():
    assert scouting_tools.ALLOWED_PENTEST_TOOL_NAMES == {
        agent_tools.NMAP_SCAN_TOOL_NAME,
        agent_tools.GOBUSTER_SCAN_TOOL_NAME,
        agent_tools.SEARCHSPLOIT_SEARCH_TOOL_NAME,
        agent_tools.SEARCHSPLOIT_VIEW_TOOL_NAME,
        agent_tools.NIKTO_SCAN_TOOL_NAME,
        agent_tools.WHATWEB_SCAN_TOOL_NAME,
        agent_tools.SMB_ENUM_TOOL_NAME,
        agent_tools.SNMP_ENUM_TOOL_NAME,
        agent_tools.TESTSSL_SCAN_TOOL_NAME,
        agent_tools.WPSCAN_ENUM_TOOL_NAME,
        agent_tools.DNS_RECON_TOOL_NAME,
        agent_tools.PACKET_CAPTURE_TOOL_NAME,
    }


def test_scouting_writer_tool_names_includes_the_new_target_touching_tools():
    # nikto_scan/whatweb_scan/smb_enum/snmp_enum all send real traffic to
    # the target, same as nmap_scan/gobuster_scan - they must be writers
    # (and therefore interrupt-gated, since INTERRUPT_GATED_TOOL_NAMES is
    # just an alias of this set) or make_guarded_tools_node's write/read
    # race guard silently stops covering them.
    assert agent_tools.NIKTO_SCAN_TOOL_NAME in scouting_tools.WRITER_TOOL_NAMES
    assert agent_tools.WHATWEB_SCAN_TOOL_NAME in scouting_tools.WRITER_TOOL_NAMES
    assert agent_tools.SMB_ENUM_TOOL_NAME in scouting_tools.WRITER_TOOL_NAMES
    assert agent_tools.SNMP_ENUM_TOOL_NAME in scouting_tools.WRITER_TOOL_NAMES
    assert scouting_tools.INTERRUPT_GATED_TOOL_NAMES is scouting_tools.WRITER_TOOL_NAMES


def test_scouting_writer_tool_names_includes_the_new_recon_tools():
    # Hand-enumerated set, not a union with ALLOWED_PENTEST_TOOL_NAMES - a new
    # target-touching tool added only to the allowed set silently escapes the
    # race guard and interrupt gating.
    new_recon_writers = {
        agent_tools.TESTSSL_SCAN_TOOL_NAME,
        agent_tools.WPSCAN_ENUM_TOOL_NAME,
        agent_tools.DNS_RECON_TOOL_NAME,
        agent_tools.PACKET_CAPTURE_TOOL_NAME,
    }
    assert new_recon_writers <= scouting_tools.WRITER_TOOL_NAMES
