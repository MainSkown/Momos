# Crawler report: `backend/src/services/agent_service.py`

Read all 1304 lines in full. Collaborators it calls (run_registry.py, kali_registry, ollama_manager, agent_checkpointer, tool_groups, the Agent and OrchestratorAgent internals) were not read here; where a test depends on their behavior, that is marked as an assumption to verify against the `role-agents-graphs.md` / `agent-core-files.md` reports.

Tier key: "pure unit" = no fakes needed; "mocked dependency" = fake db_manager/ollama_manager/kali_registry/run_registry/ws_registry/checkpointer/agent; "needs real I/O" = real DB, Docker, or Ollama.

---

## Module state: `_running_targets` and `_set_running` (lines 48-64)

- WHAT: After `_set_running(p, t, True)` then `(p, t, False)`, `_running_targets` contains/excludes `t`, and a WS `AgentRunStatus` with `running` matching is sent each time. Test that a ws_registry.send_message exception propagates to the caller and check what state `_running_targets` is left in.
  - WHY: `_set_running` mutates state before the WS send, so a failed send leaves the dict updated but the UI stale. The caller in `_run_agent` (line 957) is inside the try, so the exception goes to the except path.
  - Tier: mocked dependency (fake ws_registry).

## `_on_interrupt_response` (lines 67-117, hook registered at import)

- WHAT: Response with `agent_run_id` matching a pending interrupt pops it and calls `accept(approved)`.
  - WHY: Core approval path for every interrupt. Regression if the key changes from `agent_run_id or target_id`.
  - Tier: mocked dependency (fake run_registry dicts, fake persist_run_state).
- WHAT: Response with `agent_run_id=None`, single-agent case (`agent_run_id == target_id`). Expect `persist_run_state(status=RUNNING, remaining_seconds=run_state["time_left"])` to be called before `accept`.
  - WHY: The UI timer flip. Regression if the order is swapped (the timer would show INTERRUPTED until the next log).
  - Tier: mocked dependency.
- WHAT: Response with a stale or wrong `agent_run_id` but a valid `target_id` pending interrupt in `live_runs_for_target`. Expect fallback to the candidate, and `persist_run_state(RUNNING)` NOT called, since `agent_run_id != target_id`.
  - WHY: Verifies the fallback doesn't flip the wrong run's timer.
  - Tier: mocked dependency.
- WHAT: Second, duplicate response for the same interrupt. Expect no `accept` call and no exception; it prints and returns.
  - WHY: Double-click on approve in the UI. The `pop` must be the only resolution path.
  - Tier: mocked dependency.
- WHAT: Response with nothing pending anywhere. Expect early return with no persistence.
  - Tier: pure unit with fake dicts.
- WHAT: `pending_interrupt_tool_calls` is popped even when `pending_interrupts` is empty (lines 83-84). Check that a stale tool_calls entry does not survive a response.
  - Tier: mocked dependency.

## Prompt helpers: `_format_prompt_value`, `_render_start_prompt`, `_capability_note` (lines 120-286)

- WHAT: `_format_prompt_value`: `[]`, `None`, `""` return "Not defined"; `["80","443"]` returns "80, 443"; `0` returns "0" (not "Not defined"); `False` returns "False".
  - WHY: Falsy-but-valid values (port 0, ipv6 empty string) must render predictably in the starting prompt.
  - Tier: pure unit.
- WHAT: `_render_start_prompt` with `{{ports}}` in a template and a target whose `description` literally contains `{{ipv4}}`. Replacements run sequentially in dict order (name, description, ipv4, ...), so a placeholder injected through an earlier value is substituted by a later pass. Check whether this happens and whether it is intended.
  - WHY: Target descriptions are user-authored. A `{{ports}}` inside `name` or `description` is substituted by a later pass, which is a quirk worth pinning down.
  - Tier: pure unit.
- WHAT: `_render_start_prompt` with `starting_prompt` of `None` or `""`. `None.replace` raises AttributeError, which `_run_agent` would surface as a generic "Agent run failed". Check whether the schema forbids None.
  - WHY: Only reached if a settings row is malformed.
  - Tier: pure unit.
- WHAT: `_capability_note` with `allow_shell=False`. The returned text should list exactly `nmap_scan`, `searchsploit_search`, `searchsploit_view` plus `sorted(tool_groups.tool_names_for(enabled_tools))`. Test with `enabled_tools` both including and excluding the metasploit group. Stub `tool_groups.tool_names_for`.
  - WHY: Prompt-to-binding mismatch. A tool named in the note but not bound causes the model to call a nonexistent tool.
  - Tier: pure unit with a stubbed tool_groups.
- WHAT: `_capability_note` with `allow_shell=True, allow_install_packages=False` returns the install-disabled note. `True/True` returns exactly `""`. `False/False` returns the shell note and does NOT mention install (the shell branch short-circuits).
  - WHY: Ordering of the two `if`s. Regression if they are swapped.
  - Tier: pure unit.

## `_time_budget_exhausted` (lines 178-195)

- WHAT: `time_left=None` returns False. `timer` mode with `time_left` of 0 returns True, and -5 returns True, and 1 returns False.
  - WHY: Timer boundary. Off-by-one vs `common.py` `_time_budget_exhausted` is a real risk; the file says it "mirrors" it, but no test here enforces that.
  - Tier: pure unit.
- WHAT: `until_vectors_checked` with `safety_cap_duration=None` always returns False regardless of `time_left`. With `safety_cap_duration=0`, `time_left >= 0` is always True, so every natural exit is classified TIME_EXPIRED.
  - WHY: The `is not None` check accepts 0. Check whether the Target schema allows 0. If it does, this is a real misclassification.
  - Tier: pure unit.
- WHAT: `until_vectors_checked` with `time_left == safety_cap_duration` (exact boundary) returns True (>=).
  - WHY: Pin the boundary against the orchestrator/agent loop's own check.
  - Tier: pure unit.

## `_classify_session_outcome` (lines 198-215)

- WHAT: `final_status=PAUSED` returns PAUSED even if the time budget is exhausted.
  - WHY: A paused-then-expired run must still be resumable.
  - Tier: pure unit.
- WHAT: `finished_by_request=True` with an exhausted timer returns FINISHED, not TIME_EXPIRED.
  - WHY: The user holding "finish" at the last second must not be recorded as a time expiry.
  - Tier: pure unit.
- WHAT: `finished_by_request=False`, exhausted timer, `final_status=FINISHED` returns TIME_EXPIRED.
  - Tier: pure unit.

## `_finalize_session` (lines 229-261)

- WHAT: No `current_session_for_target` entry: returns without calling db. No session row (`get_test_session` returns None): pops the mapping and returns.
  - WHY: Stale mapping left behind would make the next `start_agent` resume a dead session.
  - Tier: mocked dependency (fake db_manager).
- WHAT: `last_resumed_at` set 90 seconds before "now" with `active_seconds=10` gives `active_seconds=100` (accumulate). `last_resumed_at` in the future (clock skew) is clamped by `max(0, ...)`.
  - WHY: Time accounting in History. Negative deltas must not reduce `active_seconds`.
  - Tier: mocked dependency. Needs a datetime seam; see Testability blockers.
- WHAT: `outcome=PAUSED`: `ended_at` stays None, mapping kept, `last_resumed_at` cleared. Any other outcome sets `ended_at`, pops the mapping, and clears `last_resumed_at`.
  - WHY: The resume contract (keep mapping on pause, which `start_agent` relies on at line 427) depends on this branch.
  - Tier: mocked dependency.
- WHAT: Called twice for the same target (after a FINISHED finalize, the mapping is gone, so the second call is a no-op). Check that it does not re-add `active_seconds`.
  - WHY: `finish_agent` PAUSED path (line 810) and the run's own post-loop path could both fire in some ordering.
  - Tier: mocked dependency.

## `_get_owned_target` (lines 291-307)

- WHAT: Missing project raises `ProjectDoesNotExistException`. Target missing or in another project raises `TargetDoesNotExistException`. Target with `project_id` as a UUID object vs a str `project.id` must match via `str()`.
  - WHY: Cross-project access guard. The UUID/str comparison is a real regression risk if one side is a UUID and the other a str.
  - Tier: mocked dependency (fake db_manager).

## `start_agent` (lines 309-534). Highest priority.

Concurrency and exclusivity:
- WHAT: Two concurrent `start_agent` calls for two different targets in the same project. Use a fake checkpointer whose `adelete_thread` yields (`await asyncio.sleep(0)`). Exactly one succeeds; the other raises `AgentAlreadyRunningException` with no second `adelete_thread` or `add_test_session`.
  - WHY: The claim at line 396 is the only thing preventing two Kali/nftables rebuilds in one project. Current code passes; it guards against a future `await` being inserted before the claim.
  - Tier: mocked dependency.
- WHAT: Same as above but for two different projects. Both must succeed (the project check is per-project).
  - WHY: Over-restriction regression.
  - Tier: mocked dependency.
- WHAT: `start_agent` twice for the same `target_id`. The second raises `AgentAlreadyRunningException` from the first check (line 313), before the project check.
  - Tier: mocked dependency.
- WHAT: Claim released when `ollama_manager.get_model_capabilities` raises. Expect `ModelNotInstalledException`, `_running_targets` without the target, session outcome FAILED, `current_session_for_target` cleared, and a subsequent start for the same target succeeding.
  - WHY: Covers the un-claim-on-failure contract at lines 511-525.
  - Tier: mocked dependency.
- WHAT: Likely BUG: the claim (line 396) is NOT released if anything between the claim and the `try` at line 509 raises. Those unprotected awaits are `adelete_thread` (line 413/417), `add_test_session` / `update_test_session` (lines 438/451), `_broadcast_session` (line 499). Write a test where the fake checkpointer's `adelete_thread` raises, and another where `_broadcast_session` raises (ws send failure). Expect `_running_targets` to be left stuck, so every later `start_agent` for the project raises `AgentAlreadyRunningException`. The `_run_agent` comment (lines 929-938) says this exact failure was fixed in one place but not here.
  - WHY: Permanent project lockout until backend restart.
  - Tier: mocked dependency.
- WHAT: Pausing or finishing during the startup window. `start_agent` returns (claim is set, `_prepare_and_run` task scheduled but not run). Then `pause_agent` / `finish_agent` run before the task starts. `live_runs_for_target` is empty, so both silently do nothing, and the run starts anyway. Expect the test to show the signal is dropped.
  - WHY: Lost pause/finish. This is a real timing window; verify it with the event-loop ordering. `finish_agent` falls through to the PAUSED branch and does nothing.
  - Tier: mocked dependency (must yield to the loop after `start_agent` returns).
- WHAT: Queued-run boundary. `start_agent` does NOT check the slot cap; the slot is acquired later inside `_run_agent`. So `start_agent` succeeds past the cap. Expect the target to be claimed (`is_project_running` True) while no `AgentRunStatus(running=True)` is sent and `get_run` still shows the previous status.
  - WHY: Observable inconsistency at the cap boundary. Document and pin it.
  - Tier: mocked dependency (fake run_registry.acquire_agent_slot that blocks).

Validation ordering:
- WHAT: `run_mode="timer"` with `task_duration` None or 0 raises `DurationNotDefinedInTarget` and leaves no claim and no session. `run_mode="until_vectors_checked"` with `task_duration=None` and `safety_cap_duration=None` must NOT raise.
  - Tier: mocked dependency. Assert no `add_test_session` call, since the check is before the claim.
- WHAT: `base_model_name=""` raises `ModelNotSelectedException` before any claim, session, or Ollama call. `parsing_model_name=""` with a valid base model must NOT raise.
  - WHY: The comment at lines 345-350 says exactly this; pin it.
  - Tier: mocked dependency.

Model install check:
- WHAT: Only `base_model_name` is checked (line 510). In multi_agent mode with `orchestrator_model_name` set to a model that is NOT installed, start succeeds. The orchestrator's later capability lookup is best-effort, so the run proceeds with defaults and fails at the first LLM call.
  - WHY: Likely real gap. Test: multi_agent, uninstalled `orchestrator_model_name`, expect `ModelNotInstalledException` at start. Similarly, scouting/pentesting/reporting model overrides are never validated here (they are resolved in orchestrator_tools.py).
  - Tier: mocked dependency.
- WHAT: A failed model check still creates and broadcasts a TestSession (with outcome FAILED) and an orphaned history row per attempt, with no AgentRun row.
  - WHY: Pins the intended behavior and catches history pollution on repeated failing starts.
  - Tier: mocked dependency.

Resume and checkpoint:
- WHAT: `existing_run.status == PAUSED` with `remaining_seconds=600` produces `duration_seconds=600`, reuses the paused session (outcome set to RUNNING, `last_resumed_at` set), and does NOT call `adelete_thread`.
  - WHY: Resume must keep the LangGraph checkpoint. Regression if the delete is not skipped.
  - Tier: mocked dependency.
- WHAT: Paused run but `get_latest_session_for_target` returns None, or returns a session whose outcome is not PAUSED. Expect a fresh TestSession and a checkpoint delete.
  - Tier: mocked dependency.
- WHAT: Stale DB row with status RUNNING or INTERRUPTED (a crash) and an empty in-memory `_running_targets` (simulated restart). Expect `start_agent` to succeed and start fresh, with `adelete_thread` called.
  - WHY: Restart recovery. `_running_targets` is in-memory, so a DB RUNNING row must not block a start.
  - Tier: mocked dependency.
- WHAT: `multi_agent` with `existing_run` None: no `adelete_thread` call. `multi_agent` with an existing row: `adelete_thread` called with exactly `f"{target_id}:{existing_run.id}"`.
  - WHY: Thread-id contract. The same string is built in `_run_orchestrator` at line 1212; see the consistency note below.
  - Tier: mocked dependency.
- WHAT: `agent_checkpointer.checkpointer is None` skips the delete entirely with no error.
  - Tier: mocked dependency.
- WHAT: Fresh session's model fields resolve per-role fallbacks: empty `scouting_model_name` stored as `base_model_name`, not "".
  - WHY: History config snapshot (comment at lines 462-470).
  - Tier: mocked dependency.
- WHAT: `duration_seconds` for `until_vectors_checked` fresh start is 0; for `timer` it is `task_duration`.
  - Tier: mocked dependency.

## `_prepare_and_run` (lines 537-636)

- WHAT: Capability lookup fails (ollama raises). The run still proceeds with `reasoning=None, context_window=None`, and `Agent` is constructed with those values.
  - WHY: Best-effort contract (comment at lines 565-570).
  - Tier: mocked dependency.
- WHAT: `project_settings.max_context_window=0` (falsy) falls back to `settings.DEFAULT_MAX_CONTEXT_WINDOW`. Detected 256k with ceiling 8192 gives `context_window=8192`.
  - WHY: The `or` treats 0 as unset. Confirm this is intended.
  - Tier: pure unit with fakes.
- WHAT: `capabilities` missing the `"context_window"` key (or None). `reasoning` is already set to the thinking value before the failing line, so the state is partially set (`reasoning` set, `context_window=None`). Expect no crash.
  - Tier: mocked dependency.
- WHAT: `kali_registry.get_manager` raises. Expect `_running_targets` popped, build status cleared, a "Could not start agent" log persisted, session FAILED, and `_run_agent` NOT called.
  - WHY: Regression guard for the "UI stuck on starting" comment at lines 618-620.
  - Tier: mocked dependency.
- WHAT: `allow_shell=False, allow_install_packages=True` gives `allow_install_packages=False` passed to `Agent`.
  - WHY: Defense-in-depth AND at line 602.
  - Tier: mocked dependency (assert the `Agent` constructor kwargs).
- WHAT: `on_stage` callback invoked from a worker thread schedules the WS message on the loop (`run_coroutine_threadsafe`) and records the build stage. Needs a running loop.
  - Tier: needs real I/O (real loop plus a thread); can be mocked with a real loop.

## `_prepare_and_run_orchestrator` (lines 639-730)

- WHAT: Likely BUG: `OrchestratorAgent(...)` construction (or `prepare_nftables`) raises AFTER `persist_run_state(RUNNING)` at line 696 has created the orchestrator AgentRun row. The except path (lines 716-728) does not persist FAILED for that row. Expect the row to stay RUNNING forever in the DB, even though the session is FAILED. Test that `persist_run_state` is called with `status=FAILED` for `orchestrator_agent_run_id`.
  - WHY: Stale RUNNING row. `get_run` would return RUNNING, and a later `start_agent` would see it as not PAUSED and start fresh.
  - Tier: mocked dependency.
- WHAT: Orchestrator model falls back to `base_model_name` when `orchestrator_model_name` is empty. The capability lookup uses the resolved name.
  - Tier: mocked dependency.
- WHAT: No `acquire_agent_slot` call in this function at all (documented intent, lines 1155-1166). With `max_concurrent_agents=1`, the orchestrator must not hold the slot. Mock `acquire_agent_slot` and assert zero calls.
  - WHY: Deadlock regression, documented in the comments.
  - Tier: mocked dependency.

## `pause_agent` (lines 732-742)

- WHAT: Calls `stop_all_for_target` for the target. Calling it when nothing is running is a no-op and does not raise.
  - Tier: mocked dependency.
- WHAT: Pausing a target owned by a different project raises `TargetDoesNotExistException` before any signal is sent.
  - Tier: mocked dependency.

## `finish_agent` (lines 744-810)

- WHAT: Live run exists with a `stop_event`. Expect `finish_intents[run]=True` set BEFORE `stop_event.set()` (verify with a stop_event fake that records `finish_intents` state at `set()` time).
  - WHY: Documented ordering invariant (lines 776-778).
  - Tier: mocked dependency.
- WHAT: Sequence pause then finish, versus finish then pause. Both must end FINISHED (not PAUSED).
  - WHY: The "held-to-finish must never be reclassified as PAUSED" rule (lines 1068-1073).
  - Tier: mocked dependency.
- WHAT: No live run, persisted status PAUSED. Expect `persist_run_state(FINISHED, remaining_seconds=0, agent_run_id=existing.id, role=...)` and `_finalize_session(FINISHED)`.
  - WHY: Resume-button "finish outright". Also verify `agent_run_id` is passed for multi_agent (lines 790-795).
  - Tier: mocked dependency.
- WHAT: No live run, persisted status FINISHED or FAILED or INTERRUPTED, or no row. Must be a no-op (no persist, no finalize).
  - Tier: mocked dependency.
- WHAT: Live run parked in `pending_interrupts` (status INTERRUPTED). `finish_agent` sets the intent and stop_event, but the run is not waiting on stop_event, so nothing happens until the interrupt is resolved. Test that the intent survives until resolution.
  - Tier: mocked dependency (needs an agent-side fake that waits on accept).
- WHAT: `finish_intents` leak. A run that ends via the except path (FAILED) never pops `finish_intents`. Check whether `cleanup_sub_run` clears it; if not, the stale entry could mark a future run for that target as finished.
  - WHY: Stale-state leak.
  - Tier: mocked dependency.

## `get_run`, `get_pending_interrupt`, `get_pending_interrupts`, `get_attack_vectors`, `get_run_tree` (lines 812-889)

- WHAT: `get_pending_interrupt` returns the direct `target_id` entry first, then the first live-run entry. With two live runs both pending, the result depends on `live_runs_for_target` set iteration order. Do NOT assert a specific one; assert only that it is one of the pending entries.
  - WHY: Non-deterministic under sets. Pin this so no one assumes ordering.
  - Tier: pure unit.
- WHAT: `get_pending_interrupts` does not duplicate `target_id` when it appears both as a direct key and in `live_runs_for_target` (the `seen` set, lines 861-871). Expect exactly one entry for the single-agent case.
  - WHY: Duplicate dialog entries in the UI.
  - Tier: pure unit.
- WHAT: `get_run` picks `role` from `pipeline_mode` and returns the matching row; in multi_agent it asks for "orchestrator".
  - Tier: mocked dependency.
- WHAT: `get_attack_vectors` and `get_run_tree` are pass-throughs after the ownership check. Test only the ownership guard (wrong-project raises). Do not test that the DB call is forwarded; that would be tautological.
  - Tier: mocked dependency.

## `is_project_running`, `get_running_target` (lines 891-901)

- WHAT: With `_running_targets = {t1: p1}`, `is_project_running(p1)` True and `is_project_running(p2)` False. `get_running_target(p1)` returns `t1`; `get_running_target(p2)` returns None.
  - WHY: The project-level exclusivity read path used by `start_agent`.
  - Tier: pure unit (set the module dict directly; clear it in a fixture).
- WHAT: If the invariant "at most one target per project" is violated by a test-set state, `get_running_target` returns an arbitrary one. Pin only the legal states.
  - Tier: pure unit.

## `_run_agent` (lines 903-1137). Highest-risk runner.

Happy and state-transition paths (mocked agent yielding scripted events):
- WHAT: Normal completion (no stop, no finish, time left > 0). Expect final status FINISHED, `_finalize_session(FINISHED)`, `_set_running(False)` last, and slot released.
  - Tier: mocked dependency.
- WHAT: `stop_event` set during the loop. Expect PAUSED persisted with `remaining_seconds=time_left`, and session outcome PAUSED (session stays open, mapping kept).
  - Tier: mocked dependency.
- WHAT: Finish intent set during the loop. Expect FINISHED persisted with `remaining_seconds=0` even if `time_left > 0`.
  - WHY: Line 1085 zeroes remaining on forced finish.
  - Tier: mocked dependency.
- WHAT: Interrupt event dict (has `accept`, `tool_calls`). Expect `pending_interrupts[agent_run_id]` set, `pending_interrupt_tool_calls` containing only `name`/`args` (no other keys), INTERRUPTED persisted, and `AgentInterruptRequest` sent with `agent_run_id`. The loop must then continue.
  - Tier: mocked dependency.
- WHAT: `context_usage` event. The WS message's `agent_run_id` must be `str(root_run.id)` and NOT `target_id`.
  - WHY: Regression pinned by the comment at lines 964-972 (the AgentLogs.vue context ring).
  - Tier: mocked dependency.
- WHAT: `agent.finish_summary` set. A "Agent finished the task: ..." log is persisted after the loop, before the status decision.
  - Tier: mocked dependency.

Failure and cleanup:
- WHAT: Exception thrown mid-loop with `run_state={"time_left": 42}`. Expect a "Agent run failed" log, FAILED persisted with `remaining_seconds=42`, session FAILED, and the finally block still releases the slot and unclaims the target.
  - Tier: mocked dependency.
- WHAT: LIKELY BUG: `kali_registry.get_manager_if_exists` or `manager.close_sessions_for_run` raises inside the `finally` (lines 1124-1132). There is no try around those awaits. Then `release_agent_slot` (line 1136) and `_set_running(False)` (line 1137) are skipped. Expect the slot leaked and the target stuck claimed. Write a test with `close_sessions_for_run` raising; the expected behavior is that the slot is still released and the target unclaimed.
  - WHY: Permanent lockout plus a leaked concurrency slot. The comment at 929-938 shows this class of bug was already hit once.
  - Tier: mocked dependency.
- WHAT: Cancellation while queued for a slot (`asyncio.CancelledError` is a BaseException, so the `except Exception` does not catch it). Expect `slot_acquired` False, so `release_agent_slot` is NOT called, `_set_running(False)` still runs, and no FAILED row is written.
  - WHY: Double-release would corrupt the semaphore count.
  - Tier: mocked dependency (fake acquire that awaits an Event that is never set, then cancel the task).
- WHAT: Queued-slot pause. `pause_agent` while the run is blocked in `acquire_agent_slot`. Once the slot is granted, the run should persist RUNNING then immediately PAUSED without making an LLM call, OR the stop should be honored before the first agent step. Pin which one happens; there is a RUNNING flicker either way.
  - Tier: mocked dependency (fake agent that records whether `start_agent` was entered).
- WHAT: Slot release happens exactly once in the success path. Count `release_agent_slot` calls.
  - Tier: mocked dependency.
- WHAT: `_set_running(True)` is only called after the slot is granted. While queued, `_running_targets` is still claimed (from `start_agent`), but no RUNNING WS message has been sent.
  - Tier: mocked dependency.
- WHAT: Concurrency boundary (for `run_registry.acquire_agent_slot`, assumed to be a semaphore keyed by project with a max). Two runs in the same project with `max=1` run one at a time; the second's `_set_running(True)` happens only after the first releases. Real behavior of the limiter lives in run_registry, so test it there and only check the call contract here.
  - Tier: mocked dependency for the contract; needs real asyncio for the true interleaving.

## `_run_orchestrator` (lines 1140-1304)

- WHAT: Thread ID consistency. `_run_orchestrator` uses `f"{target_id}:{agent_run_id}"` (line 1212). `start_agent` clears the checkpoint using `f"{target_id}:{existing_run.id}"` (line 414). These must be equal. Use a fake checkpointer to record `adelete_thread` IDs and `thread_id` from the orchestrator fake, then assert they match on a second run.
  - WHY: If the format drifts, the checkpoint is never cleared and a finished graph looks like an instant silent completion (comment at lines 399-405).
  - Tier: mocked dependency.
- WHAT: Blank or whitespace `orchestrator_starting_prompt` falls back to `default_orchestrator_prompt`.
  - Tier: pure unit (after mocking the render function).
- WHAT: Normal, pause, finish, and exception paths. Same expectations as `_run_agent`, but with no slot acquisition and `agent_run_id`/`role` passed in every persist call.
  - Tier: mocked dependency.
- WHAT: The `dict` event branch (line 1233-1238) is ignored and does not crash the loop.
  - Tier: mocked dependency.
- WHAT: Exception path: FAILED is persisted with the real `agent_run_id` (line 1288-1295) and the session is FAILED. Confirm `finish_intents` is not popped on this path (the same leak noted for `finish_agent`).
  - Tier: mocked dependency.
- WHAT: Global cap is not enforced for orchestrators. Two projects, each with a running orchestrator, both run concurrently regardless of `max_concurrent_agents`. Check whether this is intended; the docstring says the cap bounds only worker calls.
  - Tier: mocked dependency.

---

## Testability blockers

- Module-level singletons imported by name at the top of the file (`db_manager`, `ollama_manager`, `settings`, `tool_groups`, `kali_registry`, `run_registry`, `agent_checkpointer`, `ws_registry`) with no DI. Tests must use `monkeypatch` on `src.services.agent_service.<name>`. This works, but every test is coupled to the module path.
- `_running_targets` is a module-global dict with no reset helper. All concurrency tests share state, so an autouse fixture that clears it is mandatory. It is also the core state under test.
- Import-time side effect at line 117: `ws_registry.add_hook(WsTypes.AgentInterruptResponse, _on_interrupt_response)` registers a global hook on import. Importing the module in one test affects every other test that uses `ws_registry`.
- Fire-and-forget `asyncio.create_task(...)` at lines 528-534. `start_agent` returns with no handle to the background task, so tests must yield or poll for completion. Recommend returning the task (or an injectable spawner) so tests can await it. The task reference is also not stored, and Python's docs warn that unreferenced tasks can be garbage collected mid-run.
- Wall-clock dependency: `datetime.now(timezone.utc)` at lines 248 and 434 (in `_finalize_session` and `start_agent`). There is no clock seam, so `active_seconds` and session-timing tests have to monkeypatch the module's `datetime` symbol. An injectable `now()` would make these deterministic.
- `asyncio.Event()` is created inside `_run_agent` / `_run_orchestrator` and stored into the global `run_registry.stop_events`. Tests cannot inject a controllable event without patching the constructor.
- The "claim before any await" invariant (lines 385-396) is enforced only by convention. Nothing fails if someone adds an `await` above the claim. A regression test (two concurrent starts, different targets, same project) is the only guard, and it needs an `await` inside the fake checkpointer to be meaningful.
- Errors are reported with `print(...)` (for example, lines 95, 588, 621, 1101), not a logger. Tests have to use `capsys` to assert on them.
- Broad `except Exception` at several sites (lines 511, 587, 617, 678, 716, 1100, 1278) means tests for specific exception types must assert on the persisted message or status rather than on a raised exception.
- Unverified: whether importing this module triggers real I/O (Docker or Ollama connection) through `src.core` imports at lines 4-10. Confirm before writing any unit test that imports `agent_service`; if it does, that is a module-import blocker.
