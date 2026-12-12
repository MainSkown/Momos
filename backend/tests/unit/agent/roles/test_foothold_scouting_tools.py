"""agent_tools/roles/foothold_scouting_tools.py - the session-backed local
enumeration tools (local_enum/check_sudo_privileges/find_suid_binaries/
list_cron_jobs/read_foothold_file/list_processes/list_listening_ports) plus
propose_foothold_vector/finish_foothold_scouting.

None of the fixed commands these tools send (sudo -l, find, crontab -l,
cat, ps aux, ss/netstat, the local_enum.sh script) match
agent_tools.category.common._NETWORK_FACING_BINARIES, so
agent_tools._maybe_condense's real (non-mocked) code path always takes its
early "not network-facing" exit and just returns the capped raw output -
no parsing-model/Ollama call ever happens here, so it's exercised for
real rather than mocked out."""

import uuid
from unittest.mock import MagicMock

import pytest

from src.core.agent import agent_tools
from src.core.agent.agent_tools.roles import foothold_scouting_tools


@pytest.fixture
def ids():
    return {
        "project_id": str(uuid.uuid4()),
        "target_id": str(uuid.uuid4()),
        "agent_run_id": str(uuid.uuid4()),
        "foothold_id": str(uuid.uuid4()),
    }


class FakeFootholdSessionManager:
    """Hand-written stand-in for KaliManger's session surface - only
    run_in_current_session is needed here, since these tools never open,
    switch, or close a session themselves (see this role's own module
    docstring)."""

    def __init__(self):
        self.run_in_current_session_responses: list = []
        self.run_in_current_session_calls: list = []

    async def run_in_current_session(self, target_id, agent_run_id, input, wait_seconds):
        self.run_in_current_session_calls.append((input, wait_seconds))
        outcome = self.run_in_current_session_responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def fake_manager(monkeypatch):
    manager = FakeFootholdSessionManager()

    async def _get_manager(project_id, on_stage=None):
        return manager

    monkeypatch.setattr(agent_tools.kali_registry, "get_manager", _get_manager)
    return manager


async def _invoke(tool, **args):
    return await tool.ainvoke(args)


@pytest.mark.asyncio
class TestSessionBackedTools:
    async def test_local_enum_sends_the_deployed_script_path(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["linpeas-style output"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_local_enum_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "linpeas-style output" in result
        assert fake_manager.run_in_current_session_calls == [
            (foothold_scouting_tools.LOCAL_ENUM_SCRIPT_PATH,
             foothold_scouting_tools.LOCAL_ENUM_WAIT_SECONDS)
        ]
        mark_tested.assert_called_once()

    async def test_check_sudo_privileges_sends_sudo_dash_l(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["(ALL) NOPASSWD: ALL"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_check_sudo_privileges_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "NOPASSWD" in result
        assert fake_manager.run_in_current_session_calls == [
            ("sudo -l", foothold_scouting_tools.FOOTHOLD_COMMAND_WAIT_SECONDS)
        ]
        mark_tested.assert_called_once()

    async def test_find_suid_binaries_sends_the_standard_find_command(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["/usr/bin/passwd"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_find_suid_binaries_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "/usr/bin/passwd" in result
        assert fake_manager.run_in_current_session_calls == [
            (
                "find / -perm -4000 -o -perm -2000 -type f 2>/dev/null",
                foothold_scouting_tools.FIND_SUID_BINARIES_WAIT_SECONDS,
            )
        ]
        mark_tested.assert_called_once()

    async def test_list_cron_jobs_sends_crontab_and_etc_cron_listing(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["* * * * * /opt/backup.sh"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_list_cron_jobs_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "/opt/backup.sh" in result
        [(sent_command, wait_seconds)] = fake_manager.run_in_current_session_calls
        assert sent_command.startswith("crontab -l")
        assert "/etc/cron.d/" in sent_command
        assert "/etc/cron.daily/" in sent_command
        assert "/etc/cron.hourly/" in sent_command
        assert "/etc/cron.weekly/" in sent_command
        assert wait_seconds == foothold_scouting_tools.FOOTHOLD_COMMAND_WAIT_SECONDS
        mark_tested.assert_called_once()

    async def test_read_foothold_file_sends_cat_with_the_quoted_path(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["root:x:0:0:root:/root:/bin/bash"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_read_foothold_file_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool, path="/etc/passwd")

        assert "root:x:0:0:root" in result
        assert fake_manager.run_in_current_session_calls == [
            ("cat /etc/passwd", foothold_scouting_tools.FOOTHOLD_COMMAND_WAIT_SECONDS)
        ]
        mark_tested.assert_called_once()

    async def test_read_foothold_file_quotes_a_path_with_a_space(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["contents"]
        tool = foothold_scouting_tools.create_read_foothold_file_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=MagicMock(), on_raw_output=MagicMock(),
        )

        await _invoke(tool, path="/tmp/my notes.txt")

        [(sent_command, _)] = fake_manager.run_in_current_session_calls
        assert sent_command == "cat '/tmp/my notes.txt'"

    async def test_list_processes_sends_ps_aux(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["root 1 0.0 0.1 ... /sbin/init"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_list_processes_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "/sbin/init" in result
        assert fake_manager.run_in_current_session_calls == [
            ("ps aux", foothold_scouting_tools.FOOTHOLD_COMMAND_WAIT_SECONDS)
        ]
        mark_tested.assert_called_once()

    async def test_list_listening_ports_sends_ss_with_netstat_fallback(self, fake_manager, ids):
        fake_manager.run_in_current_session_responses = ["LISTEN 0 128 0.0.0.0:22"]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_list_listening_ports_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "0.0.0.0:22" in result
        assert fake_manager.run_in_current_session_calls == [
            (
                "ss -tulnp 2>/dev/null || netstat -tulnp 2>/dev/null",
                foothold_scouting_tools.FOOTHOLD_COMMAND_WAIT_SECONDS,
            )
        ]
        mark_tested.assert_called_once()

    async def test_a_session_error_is_reported_without_marking_tested(self, fake_manager, ids):
        from src.core.kali_integration.kali_session import KaliSessionError

        fake_manager.run_in_current_session_responses = [KaliSessionError("session is gone")]
        mark_tested = MagicMock()
        tool = foothold_scouting_tools.create_check_sudo_privileges_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"],
            on_enumeration=MagicMock(), mark_tested=mark_tested, on_raw_output=MagicMock(),
        )

        result = await _invoke(tool)

        assert "session is gone" in result
        mark_tested.assert_not_called()


def _wire_db(monkeypatch):
    fake_db = MagicMock()
    fake_db.add_foothold_attack_vector.side_effect = lambda v: v
    monkeypatch.setattr(foothold_scouting_tools, "db_manager", fake_db)

    async def _noop_broadcast(*args, **kwargs):
        return None

    monkeypatch.setattr(
        foothold_scouting_tools.run_registry, "broadcast_foothold_attack_vector", _noop_broadcast
    )
    return fake_db


@pytest.mark.asyncio
class TestProposeFootholdVector:
    async def test_rejected_before_any_real_tool_call(self, monkeypatch, ids):
        fake_db = _wire_db(monkeypatch)
        tool = foothold_scouting_tools.create_propose_foothold_vector_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"], ids["foothold_id"],
            has_tested=lambda: False,
        )

        result = await tool.ainvoke({"descriptions": ["world-writable SUID backup script"]})

        assert "haven't actually run anything" in result
        fake_db.add_foothold_attack_vector.assert_not_called()

    async def test_empty_batch_rejected(self, monkeypatch, ids):
        fake_db = _wire_db(monkeypatch)
        tool = foothold_scouting_tools.create_propose_foothold_vector_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"], ids["foothold_id"],
            has_tested=lambda: True,
        )

        result = await tool.ainvoke({"descriptions": ["   ", ""]})

        assert "cannot be empty" in result
        fake_db.add_foothold_attack_vector.assert_not_called()

    async def test_new_description_persisted_with_the_right_foothold_id(self, monkeypatch, ids):
        fake_db = _wire_db(monkeypatch)
        tool = foothold_scouting_tools.create_propose_foothold_vector_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"], ids["foothold_id"],
            has_tested=lambda: True,
        )

        result = await tool.ainvoke(
            {"descriptions": ["world-writable SUID backup script"]}
        )

        assert "Recorded 1 attack vector" in result
        fake_db.add_foothold_attack_vector.assert_called_once()
        saved_vector = fake_db.add_foothold_attack_vector.call_args.args[0]
        assert saved_vector.description == "world-writable SUID backup script"
        assert str(saved_vector.foothold_id) == ids["foothold_id"]
        assert str(saved_vector.project_id) == ids["project_id"]
        assert str(saved_vector.target_id) == ids["target_id"]
        assert str(saved_vector.discovered_by_run_id) == ids["agent_run_id"]
        assert not hasattr(saved_vector, "session_id")

    async def test_duplicate_per_register_proposed_is_skipped_not_persisted_twice(
        self, monkeypatch, ids
    ):
        fake_db = _wire_db(monkeypatch)
        seen = set()

        def register_proposed(description: str) -> bool:
            if description in seen:
                return False
            seen.add(description)
            return True

        tool = foothold_scouting_tools.create_propose_foothold_vector_tool(
            ids["project_id"], ids["target_id"], ids["agent_run_id"], ids["foothold_id"],
            has_tested=lambda: True,
            register_proposed=register_proposed,
        )

        first = await tool.ainvoke({"descriptions": ["same vector"]})
        second = await tool.ainvoke({"descriptions": ["same vector"]})

        assert "Recorded 1 attack vector" in first
        assert "Recorded 1 attack vector" not in second
        assert "Skipped 1 already-proposed duplicate" in second
        fake_db.add_foothold_attack_vector.assert_called_once()


@pytest.mark.asyncio
async def test_finish_foothold_scouting_calls_on_finish_with_the_summary():
    calls = []
    tool = foothold_scouting_tools.create_finish_foothold_scouting_tool(
        on_finish=lambda s: calls.append(s)
    )

    result = await tool.ainvoke({"summary": "enumerated the whole host"})

    assert calls == ["enumerated the whole host"]
    assert "Ending the run now" in result


def test_tool_name_set_membership_is_exact():
    assert foothold_scouting_tools.WRITER_TOOL_NAMES == {
        foothold_scouting_tools.LOCAL_ENUM_TOOL_NAME,
        foothold_scouting_tools.CHECK_SUDO_PRIVILEGES_TOOL_NAME,
        foothold_scouting_tools.FIND_SUID_BINARIES_TOOL_NAME,
        foothold_scouting_tools.LIST_CRON_JOBS_TOOL_NAME,
        foothold_scouting_tools.READ_FOOTHOLD_FILE_TOOL_NAME,
        foothold_scouting_tools.LIST_PROCESSES_TOOL_NAME,
        foothold_scouting_tools.LIST_LISTENING_PORTS_TOOL_NAME,
    }
    assert foothold_scouting_tools.READER_TOOL_NAMES == {
        foothold_scouting_tools.PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME
    }
    assert (
        foothold_scouting_tools.INTERRUPT_GATED_TOOL_NAMES
        is foothold_scouting_tools.WRITER_TOOL_NAMES
    )
    assert foothold_scouting_tools.ALWAYS_INTERRUPT_TOOL_NAMES == set()
