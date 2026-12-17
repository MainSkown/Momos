"""Unit tests for backend/src/core/agent/run_registry.py.

See docs/testing-plan.md's "Agent / orchestration layer" bullet under
§1.4 and docs/testing-crawler-reports/agent-core-files.md's run_registry.py
section. Named bug under test here: release_agent_slot clamps the
per-project count at 0 but used to release the GLOBAL semaphore
unconditionally, so calling it more times than a slot was acquired
permanently raised the global concurrency cap above
GLOBAL_MAX_CONCURRENT_AGENTS - see
test_release_agent_slot_called_twice_does_not_raise_the_global_cap.

The global cap is now read live from UserSettings (DB-backed, editable
from Settings) on every acquire via _current_global_cap, instead of a
fixed asyncio.Semaphore sized once at import time - see
TestGlobalCapIsLive below for the behavior this unlocks.

Module-level mutable globals (pending_interrupts, live_runs_for_target,
_project_slot_counts, _global_slot_count, ...) have no reset function
(see agent-core-files.md's own testability-blockers section) -
_reset_run_registry_globals clears/rebuilds them before every test here.
"""

import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest

from src.core.agent import run_registry
from src.schemas.agent_run_scheme import AgentRun, AgentRunState
from src.schemas.foothold_scheme import Foothold, FootholdAttackVector
from src.websocket import FootholdAttackVectorUpdate, FootholdUpdate


@pytest.fixture(autouse=True)
def _reset_run_registry_globals():
    run_registry.pending_interrupts.clear()
    run_registry.pending_interrupt_tool_calls.clear()
    run_registry.live_runs_for_target.clear()
    run_registry.stop_events.clear()
    run_registry.run_states.clear()
    run_registry.finish_intents.clear()
    run_registry.current_session_for_target.clear()
    run_registry._project_slot_counts.clear()
    run_registry._global_slot_count = 0
    run_registry._project_slot_condition = asyncio.Condition()
    yield


def _set_global_cap(monkeypatch, value: int):
    """Replaces _current_global_cap with a fake that returns a fixed
    value - the global cap is now DB-backed (UserSettings), not
    settings.GLOBAL_MAX_CONCURRENT_AGENTS, so tests no longer touch
    settings or a real semaphore at all."""
    monkeypatch.setattr(run_registry, "_current_global_cap", AsyncMock(return_value=value))


class TestAcquireAndReleaseAgentSlot:
    async def test_a_second_caller_for_the_same_project_blocks_until_release(self, monkeypatch):
        _set_global_cap(monkeypatch, 5)
        await run_registry.acquire_agent_slot("proj1", 1)

        task = asyncio.create_task(run_registry.acquire_agent_slot("proj1", 1))
        await asyncio.sleep(0.05)
        assert not task.done()

        await run_registry.release_agent_slot("proj1")
        await asyncio.wait_for(task, timeout=1)
        await run_registry.release_agent_slot("proj1")

    async def test_the_global_cap_blocks_a_third_project_even_with_room_per_project(
        self, monkeypatch
    ):
        _set_global_cap(monkeypatch, 2)
        await run_registry.acquire_agent_slot("p1", 5)
        await run_registry.acquire_agent_slot("p2", 5)

        task = asyncio.create_task(run_registry.acquire_agent_slot("p3", 5))
        await asyncio.sleep(0.05)
        assert not task.done()

        await run_registry.release_agent_slot("p1")
        await asyncio.wait_for(task, timeout=1)
        await run_registry.release_agent_slot("p2")
        await run_registry.release_agent_slot("p3")

    async def test_cancelling_a_waiter_blocked_on_the_global_cap_leaves_both_counters_unchanged(
        self, monkeypatch
    ):
        """Under the old design, a waiter blocked specifically on the
        global semaphore had already incremented the per-project count
        before that second, separate await - so a cancellation there had
        to roll the per-project count back by hand. The new design checks
        and increments both counters together, inside one locked block,
        with no await in between - so a cancellation while blocked in the
        wait loop happens strictly BEFORE either counter is touched, and
        neither needs to be "rolled back" because neither was ever
        mutated. This proves that equivalent guarantee: project p2's count
        AND the global count are both exactly what they were before the
        cancelled acquire started."""
        _set_global_cap(monkeypatch, 1)
        await run_registry.acquire_agent_slot("p1", 5)
        assert run_registry._global_slot_count == 1

        task = asyncio.create_task(run_registry.acquire_agent_slot("p2", 5))
        await asyncio.sleep(0.05)
        assert run_registry._project_slot_counts.get("p2", 0) == 0

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert run_registry._project_slot_counts.get("p2", 0) == 0
        assert run_registry._global_slot_count == 1
        await run_registry.release_agent_slot("p1")

    async def test_max_concurrent_agents_zero_clamps_to_one_slot_not_zero(self, monkeypatch):
        _set_global_cap(monkeypatch, 5)
        await run_registry.acquire_agent_slot("p1", 0)

        task = asyncio.create_task(run_registry.acquire_agent_slot("p1", 0))
        await asyncio.sleep(0.05)
        assert not task.done()

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await run_registry.release_agent_slot("p1")

    async def test_release_agent_slot_called_twice_does_not_raise_the_global_cap(
        self, monkeypatch
    ):
        """Fixed version of agent-core-files.md's finding 5: a double
        release used to leave the global semaphore holding MORE available
        slots than GLOBAL_MAX_CONCURRENT_AGENTS ever allowed, because
        release_agent_slot clamped _project_slot_counts with max(0, ...)
        but decremented the global count unconditionally on every call,
        with no matching guard. Now the global decrement is guarded
        behind the same per-project-count check (and lock), so a release
        that finds nothing actually held for this project is a no-op
        rather than also decrementing the global count below zero."""
        _set_global_cap(monkeypatch, 1)
        await run_registry.acquire_agent_slot("p1", 1)

        await run_registry.release_agent_slot("p1")
        await run_registry.release_agent_slot("p1")

        assert run_registry._project_slot_counts.get("p1", 0) == 0
        assert run_registry._global_slot_count == 0


class TestGlobalCapIsLive:
    """The whole reason acquire_agent_slot now polls _current_global_cap
    instead of blocking on a semaphore sized once at import time: a cap
    raised in Settings while a caller is already waiting takes effect
    without anyone releasing a slot or restarting the backend."""

    async def test_raising_the_cap_while_a_caller_is_blocked_unblocks_it_without_any_release(
        self, monkeypatch
    ):
        monkeypatch.setattr(run_registry, "_GLOBAL_CAP_POLL_INTERVAL", 0.05)
        cap = AsyncMock(return_value=1)
        monkeypatch.setattr(run_registry, "_current_global_cap", cap)

        await run_registry.acquire_agent_slot("p1", 5)

        task = asyncio.create_task(run_registry.acquire_agent_slot("p2", 5))
        await asyncio.sleep(0.1)
        assert not task.done()

        cap.return_value = 2
        await asyncio.wait_for(task, timeout=1)

        assert run_registry._global_slot_count == 2
        await run_registry.release_agent_slot("p1")
        await run_registry.release_agent_slot("p2")

    async def test_lowering_the_cap_below_held_slots_does_not_evict_an_already_held_slot(
        self, monkeypatch
    ):
        cap = AsyncMock(return_value=2)
        monkeypatch.setattr(run_registry, "_current_global_cap", cap)

        await run_registry.acquire_agent_slot("p1", 5)
        await run_registry.acquire_agent_slot("p2", 5)
        assert run_registry._global_slot_count == 2

        cap.return_value = 1
        await asyncio.sleep(0.05)

        assert run_registry._global_slot_count == 2
        assert run_registry._project_slot_counts["p1"] == 1
        assert run_registry._project_slot_counts["p2"] == 1

        task = asyncio.create_task(run_registry.acquire_agent_slot("p3", 5))
        await asyncio.sleep(0.05)
        assert not task.done()

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await run_registry.release_agent_slot("p1")
        await run_registry.release_agent_slot("p2")

    async def test_a_non_positive_cap_floors_to_one_slot_instead_of_blocking_forever_or_unbounded(
        self, monkeypatch
    ):
        _set_global_cap(monkeypatch, 0)

        await run_registry.acquire_agent_slot("p1", 5)
        assert run_registry._global_slot_count == 1

        task = asyncio.create_task(run_registry.acquire_agent_slot("p2", 5))
        await asyncio.sleep(0.05)
        assert not task.done()
        assert run_registry._global_slot_count == 1

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await run_registry.release_agent_slot("p1")


class TestPersistRunState:
    @pytest.fixture(autouse=True)
    def _patch_dependencies(self, monkeypatch, fake_db_manager):
        self.fake_db_manager = fake_db_manager
        self.fake_ws_registry = AsyncMock()
        monkeypatch.setattr(run_registry, "db_manager", fake_db_manager)
        monkeypatch.setattr(run_registry, "ws_registry", self.fake_ws_registry)

    def _agent_run(self, **overrides):
        defaults = dict(
            id=uuid.uuid4(),
            status=AgentRunState.RUNNING,
            remaining_seconds=0,
            project_id=uuid.uuid4(),
            target_id=uuid.uuid4(),
            role="single_agent",
        )
        defaults.update(overrides)
        return AgentRun(**defaults)

    async def test_agent_run_id_none_routes_to_upsert_not_save(self):
        saved = self._agent_run()
        self.fake_db_manager.upsert_agent_run.return_value = saved

        result = await run_registry.persist_run_state(
            project_id=str(saved.project_id),
            target_id=str(saved.target_id),
            status=AgentRunState.RUNNING,
            remaining_seconds=10,
        )

        self.fake_db_manager.upsert_agent_run.assert_called_once()
        self.fake_db_manager.save_agent_run.assert_not_called()
        assert result is saved
        self.fake_ws_registry.send_message.assert_called_once()

    async def test_a_supplied_agent_run_id_routes_to_save_not_upsert(self):
        saved = self._agent_run()
        self.fake_db_manager.save_agent_run.return_value = saved

        result = await run_registry.persist_run_state(
            project_id=str(saved.project_id),
            target_id=str(saved.target_id),
            status=AgentRunState.RUNNING,
            remaining_seconds=10,
            agent_run_id=str(saved.id),
        )

        self.fake_db_manager.save_agent_run.assert_called_once()
        self.fake_db_manager.upsert_agent_run.assert_not_called()
        assert result is saved

    async def test_the_current_session_for_the_target_is_stamped_onto_the_row(self):
        target_id = str(uuid.uuid4())
        session_id = str(uuid.uuid4())
        run_registry.current_session_for_target[target_id] = session_id
        self.fake_db_manager.upsert_agent_run.side_effect = lambda run: run

        saved = await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=target_id,
            status=AgentRunState.RUNNING,
            remaining_seconds=10,
        )

        assert str(saved.session_id) == session_id

    async def test_negative_remaining_seconds_is_clamped_to_zero(self):
        self.fake_db_manager.upsert_agent_run.side_effect = lambda run: run

        saved = await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            status=AgentRunState.RUNNING,
            remaining_seconds=-5.9,
        )

        assert saved.remaining_seconds == 0

    async def test_passing_foothold_attack_vector_id_on_every_call_keeps_it_set(self):
        """The 'safe when done right' half of the wipe-on-omission trap:
        persist_run_state builds a brand-new AgentRun row on every call
        (save_agent_run is a plain merge-by-id, not a partial update), so
        a caller that passes foothold_attack_vector_id on every single
        call for the same agent_run_id keeps it set across repeated
        status updates."""
        agent_run_id = str(uuid.uuid4())
        foothold_attack_vector_id = str(uuid.uuid4())
        self.fake_db_manager.save_agent_run.side_effect = lambda run: run

        await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            status=AgentRunState.RUNNING,
            remaining_seconds=10,
            agent_run_id=agent_run_id,
            foothold_attack_vector_id=foothold_attack_vector_id,
        )
        second = await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            status=AgentRunState.RUNNING,
            remaining_seconds=5,
            agent_run_id=agent_run_id,
            foothold_attack_vector_id=foothold_attack_vector_id,
        )

        assert str(second.foothold_attack_vector_id) == foothold_attack_vector_id

    async def test_omitting_foothold_attack_vector_id_on_a_later_call_wipes_it_back_to_none(self):
        """The trap itself: persist_run_state builds a fresh AgentRun on
        every call, so a second call for the same agent_run_id that omits
        foothold_attack_vector_id silently wipes it back to None instead
        of preserving whatever the first call set. This is deliberately
        NOT fixed in this subtask - each future call site touching a
        foothold sub-run is responsible for passing it on every call."""
        agent_run_id = str(uuid.uuid4())
        foothold_attack_vector_id = str(uuid.uuid4())
        self.fake_db_manager.save_agent_run.side_effect = lambda run: run

        await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            status=AgentRunState.RUNNING,
            remaining_seconds=10,
            agent_run_id=agent_run_id,
            foothold_attack_vector_id=foothold_attack_vector_id,
        )
        second = await run_registry.persist_run_state(
            project_id=str(uuid.uuid4()),
            target_id=str(uuid.uuid4()),
            status=AgentRunState.RUNNING,
            remaining_seconds=5,
            agent_run_id=agent_run_id,
        )

        assert second.foothold_attack_vector_id is None

    async def test_an_invalid_agent_run_id_raises_before_any_database_call(self):
        with pytest.raises(ValueError):
            await run_registry.persist_run_state(
                project_id=str(uuid.uuid4()),
                target_id=str(uuid.uuid4()),
                status=AgentRunState.RUNNING,
                remaining_seconds=10,
                agent_run_id="not-a-uuid",
            )
        self.fake_db_manager.save_agent_run.assert_not_called()
        self.fake_db_manager.upsert_agent_run.assert_not_called()


class TestBroadcastFoothold:
    async def test_sends_a_foothold_update_with_the_right_project_target_and_payload(
        self, monkeypatch
    ):
        fake_ws_registry = AsyncMock()
        monkeypatch.setattr(run_registry, "ws_registry", fake_ws_registry)
        foothold = Foothold(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            target_id=uuid.uuid4(),
            host="10.0.0.5",
            protocol="ssh",
            username="www-data",
        )

        await run_registry.broadcast_foothold(foothold)

        fake_ws_registry.send_message.assert_called_once()
        (sent,), _ = fake_ws_registry.send_message.call_args
        assert isinstance(sent, FootholdUpdate)
        assert sent.project_id == str(foothold.project_id)
        assert sent.target_id == str(foothold.target_id)
        assert sent.foothold.id == foothold.id
        assert sent.foothold.host == "10.0.0.5"


class TestBroadcastFootholdAttackVector:
    async def test_sends_a_foothold_attack_vector_update_with_the_right_payload(
        self, monkeypatch
    ):
        fake_ws_registry = AsyncMock()
        monkeypatch.setattr(run_registry, "ws_registry", fake_ws_registry)
        vector = FootholdAttackVector(
            id=uuid.uuid4(),
            foothold_id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            target_id=uuid.uuid4(),
            name="SUID backup binary",
            description="SUID binary on /usr/local/bin/backup",
        )

        await run_registry.broadcast_foothold_attack_vector(vector)

        fake_ws_registry.send_message.assert_called_once()
        (sent,), _ = fake_ws_registry.send_message.call_args
        assert isinstance(sent, FootholdAttackVectorUpdate)
        assert sent.project_id == str(vector.project_id)
        assert sent.target_id == str(vector.target_id)
        assert sent.vector.id == vector.id
        assert sent.vector.description == "SUID binary on /usr/local/bin/backup"


class TestStartSubRun:
    @pytest.fixture(autouse=True)
    def _patch_dependencies(self, monkeypatch, fake_db_manager):
        self.fake_db_manager = fake_db_manager
        self.fake_ws_registry = AsyncMock()
        monkeypatch.setattr(run_registry, "db_manager", fake_db_manager)
        monkeypatch.setattr(run_registry, "ws_registry", self.fake_ws_registry)

    async def test_registers_the_new_run_id_in_the_targets_live_set(self):
        target_id = str(uuid.uuid4())
        saved = AgentRun(
            id=uuid.uuid4(),
            status=AgentRunState.RUNNING,
            remaining_seconds=0,
            project_id=uuid.uuid4(),
            target_id=uuid.UUID(target_id),
            role="scouting",
        )
        self.fake_db_manager.add_to_database.return_value = saved

        result = await run_registry.start_sub_run(
            project_id=str(saved.project_id),
            target_id=target_id,
            role="scouting",
            parent_run_id=None,
        )

        assert str(result.id) in run_registry.live_runs_for_target[target_id]

    async def test_foothold_attack_vector_id_is_stamped_onto_the_persisted_run(self):
        target_id = str(uuid.uuid4())
        foothold_attack_vector_id = str(uuid.uuid4())
        self.fake_db_manager.add_to_database.side_effect = lambda run: run

        result = await run_registry.start_sub_run(
            project_id=str(uuid.uuid4()),
            target_id=target_id,
            role="pentesting",
            parent_run_id=None,
            foothold_attack_vector_id=foothold_attack_vector_id,
        )

        assert str(result.foothold_attack_vector_id) == foothold_attack_vector_id

    async def test_omitting_foothold_attack_vector_id_leaves_it_none(self):
        target_id = str(uuid.uuid4())
        self.fake_db_manager.add_to_database.side_effect = lambda run: run

        result = await run_registry.start_sub_run(
            project_id=str(uuid.uuid4()),
            target_id=target_id,
            role="pentesting",
            parent_run_id=None,
        )

        assert result.foothold_attack_vector_id is None


class TestCleanupSubRun:
    def test_is_idempotent_for_an_unknown_run_or_target(self):
        run_registry.cleanup_sub_run("no-such-target", "no-such-run")
        run_registry.cleanup_sub_run("no-such-target", "no-such-run")

    def test_removes_the_target_key_once_the_last_run_is_gone(self):
        target_id, run_id = "t1", "r1"
        run_registry.live_runs_for_target[target_id] = {run_id}

        run_registry.cleanup_sub_run(target_id, run_id)

        assert target_id not in run_registry.live_runs_for_target

    def test_keeps_the_target_key_while_a_sibling_run_remains(self):
        target_id = "t1"
        run_registry.live_runs_for_target[target_id] = {"r1", "r2"}

        run_registry.cleanup_sub_run(target_id, "r1")

        assert run_registry.live_runs_for_target[target_id] == {"r2"}

    def test_pops_every_other_per_run_dict_entry_too(self):
        target_id, run_id = "t1", "r1"
        run_registry.live_runs_for_target[target_id] = {run_id}
        run_registry.pending_interrupts[run_id] = lambda approved: None
        run_registry.stop_events[run_id] = asyncio.Event()
        run_registry.run_states[run_id] = {"time_left": 5}
        run_registry.finish_intents[run_id] = True

        run_registry.cleanup_sub_run(target_id, run_id)

        assert run_id not in run_registry.pending_interrupts
        assert run_id not in run_registry.stop_events
        assert run_id not in run_registry.run_states
        assert run_id not in run_registry.finish_intents


class TestStopSignalFanout:
    def test_stop_all_for_target_sets_every_live_runs_stop_event(self):
        target_id = "t1"
        a, b = asyncio.Event(), asyncio.Event()
        run_registry.live_runs_for_target[target_id] = {"a", "b"}
        run_registry.stop_events["a"] = a
        run_registry.stop_events["b"] = b

        run_registry.stop_all_for_target(target_id)

        assert a.is_set() and b.is_set()

    def test_stop_other_runs_for_target_skips_the_callers_own_event_by_identity(self):
        target_id = "t1"
        own = asyncio.Event()
        sibling = asyncio.Event()
        run_registry.live_runs_for_target[target_id] = {"own", "sibling"}
        run_registry.stop_events["own"] = own
        run_registry.stop_events["sibling"] = sibling

        run_registry.stop_other_runs_for_target(target_id, own)

        assert not own.is_set()
        assert sibling.is_set()

    def test_stop_other_runs_for_target_uses_identity_not_equality(self):
        """Two distinct asyncio.Event() instances are never == equal (no
        __eq__ override), so this only guards against a regression that
        swaps `is not` for `!=` and happens to still work by luck."""
        target_id = "t1"
        own = asyncio.Event()
        look_alike = asyncio.Event()
        run_registry.live_runs_for_target[target_id] = {"own", "look_alike"}
        run_registry.stop_events["own"] = own
        run_registry.stop_events["look_alike"] = look_alike

        run_registry.stop_other_runs_for_target(target_id, own)

        assert look_alike.is_set()
        assert not own.is_set()


class TestRenderToolCallContent:
    def test_nmap_scan_shows_ports_and_script_flag(self):
        content = run_registry.render_tool_call_content(
            "nmap_scan", {"ports": "21,80", "run_default_scripts": True}
        )
        assert content == "ports=21,80 (-sC)"

    def test_nmap_scan_with_no_ports_shows_default(self):
        content = run_registry.render_tool_call_content("nmap_scan", {})
        assert content == "ports=default"

    def test_hydra_bruteforce_falls_back_to_username_list(self):
        content = run_registry.render_tool_call_content(
            "hydra_bruteforce", {"service": "ftp", "username_list": "/wordlists/users.txt"}
        )
        assert content == "ftp: /wordlists/users.txt"

    def test_report_outcome_shows_outcome_and_summary(self):
        content = run_registry.render_tool_call_content(
            "report_outcome", {"outcome": "vulnerable", "summary": "anon ftp login"}
        )
        assert content == "[vulnerable] anon ftp login"

    @pytest.mark.parametrize("tool_name", ["propose_attack_vector", "propose_foothold_vector"])
    def test_propose_tools_list_each_vector_by_name_and_port(self, tool_name):
        content = run_registry.render_tool_call_content(
            tool_name,
            {
                "vectors": [
                    {"name": "vsftpd backdoor", "port": 21, "description": "x" * 500},
                    {"name": "anon smb share", "port": None, "description": "y"},
                    {"name": "weak sudo rule", "description": "z"},
                ]
            },
        )
        assert content == "vsftpd backdoor (port 21); anon smb share; weak sudo rule"

    def test_propose_attack_vector_tolerates_a_malformed_item(self):
        content = run_registry.render_tool_call_content(
            "propose_attack_vector", {"vectors": ["just a string", {"port": 80}]}
        )
        assert "just a string" in content

    def test_unknown_tool_name_falls_back_to_a_key_value_join(self):
        content = run_registry.render_tool_call_content("some_future_tool", {"a": 1, "b": "x"})
        assert content == "a=1, b=x"


class TestMessageToLogSpecs:
    def test_ai_message_reasoning_content_is_shown_instead_of_visible_content(self):
        from langchain_core.messages import AIMessage

        message = AIMessage(
            content="visible narration",
            additional_kwargs={"reasoning_content": "the actual reasoning"},
        )

        specs = run_registry.message_to_log_specs(message)

        assert specs == [("thinking", "the actual reasoning", None, None)]

    def test_ai_message_with_n_tool_calls_produces_n_tool_specs(self):
        from langchain_core.messages import AIMessage

        message = AIMessage(
            content="",
            tool_calls=[
                {"name": "nmap_scan", "args": {}, "id": "1"},
                {"name": "list_sessions", "args": {}, "id": "2"},
            ],
        )

        specs = run_registry.message_to_log_specs(message)

        assert [s[2] for s in specs] == ["nmap_scan", "list_sessions"]

    def test_searchsploit_view_swaps_display_and_raw_output(self):
        from langchain_core.messages import ToolMessage

        message = ToolMessage(
            content="full raw exploit source",
            name="searchsploit_view",
            tool_call_id="1",
            artifact="short parsed summary",
        )

        specs = run_registry.message_to_log_specs(message)

        assert specs == [("action", "short parsed summary", None, "full raw exploit source")]

    def test_other_tool_message_keeps_content_as_display_and_artifact_as_raw(self):
        from langchain_core.messages import ToolMessage

        message = ToolMessage(
            content="Found 1 open port(s)",
            name="nmap_scan",
            tool_call_id="1",
            artifact="21/tcp open ftp",
        )

        specs = run_registry.message_to_log_specs(message)

        assert specs == [("action", "Found 1 open port(s)", None, "21/tcp open ftp")]
