# Crawler report: `backend/src/core/agent/roles/tools/*.py`

Scope: `orchestrator_tools.py`, `pentesting_tools.py`, `reporting_tools.py`, `scouting_tools.py`, `single_agent_vector_tools.py` — all five read in full. Helpers they call but that are outside scope were NOT read: `roles/common.py` (`make_guarded_tools_node`, `render_target_prompt`, `resolve_model_capabilities`), `agent_tools.py` (`_require_tested`, `_verify_claim_against_evidence`, `build_*_agent_tools`), `run_registry.py` internals, and `db_manager` semantics. Where a finding depends on them, it is marked "assumed". Tiers: "pure unit", "mocked dependency" (fake DB / fake agent async generator / stubbed run_registry and ws_registry), "needs real I/O" (real DB or real asyncio interleaving).

---

# orchestrator_tools.py

## Writer/reader ordering hazard (module-level WRITER_TOOL_NAMES / READER_TOOL_NAMES)
- WHAT: The turn-level guard (`make_guarded_tools_node`, assumed) must reject a whole turn that contains `request_report` together with `dispatch_pentest_batch` or `run_scouting`. It must return a ToolMessage for every tool_call_id in that turn and execute none of them. Test with a turn containing [dispatch_pentest_batch(["A"]), request_report("A")] and assert no sub-run was started, no vector status changed, and every tool_call_id got a response.
- WHAT: Assert that the guard is actually wired with these exact sets for the orchestrator role. A regression that drops `request_report` from READER_TOOL_NAMES, or adds it to WRITER_TOOL_NAMES, should fail.
- WHY: This is the one ordering hazard the module documents. A reporting run that reads a vector while its pentest is in flight would produce a vulnerability record from an incomplete transcript.
- WHAT (gap): Two `request_report` calls for the same vector in one turn. Both pass the `linked_vulnerability_id is None` check before either writes the link, so two reporting sub-runs and two Vulnerability rows are created. Assumed: the guard only rejects writer+reader mixes, so two readers pass.
- Tier: mocked dependency for the guard wiring and turn rejection. Duplicate-report race is "needs real I/O" or asyncio-gated mocks.

## _drain_sub_agent
- WHAT: An `interrupt` event sets `run_registry.pending_interrupts[agent_run_id]` and `pending_interrupt_tool_calls`, persists status INTERRUPTED with the right parent_run_id/attack_vector_id, and sends an AgentInterruptRequest. A `context_usage` event sends AgentContextUsage and does not persist. Other dict events are not persisted as logs.
- WHAT: Non-dict events go through `message_to_log_specs` and each spec is persisted with the correct agent_run_id and role.
- WHAT (edge): An interrupt event missing `accept` or `tool_calls` raises KeyError mid-stream. Confirm this propagates into the callers' `except`/`finally` and does not leave the run stuck.
- WHY: Interrupts from sub-agents are the only human-approval path for pentesting and scouting. A dropped `parent_run_id` gets silently wiped to None on the next status update (the docstring says so).
- Tier: mocked dependency (fake async generator yielding dicts and message objects; stub ws_registry and run_registry).

## create_run_scouting_tool -> run_scouting
- WHAT: Failure path. If `_drain_sub_agent` raises, the `finally` still persists FINISHED and calls `cleanup_sub_run`, but `on_scouting_done()` is not called and the exception escapes to the tool node. Pin the intended behavior with a test. Is a crashed scouting run "finished" and should the orchestrator be told that?
- WHAT: The returned summary counts ALL PENDING vectors for the target, not the ones this scouting run added. On a second run the message overstates what was just found. Test with 2 pending from an earlier run plus 0 new, and assert the message.
- WHAT: `model_name` falls back from `scouting_model_name` to `base_model_name` when the first is empty. Test with an empty string and with None.
- WHY: The orchestrator's next decision reads this string. Misreporting it leads to dispatching nothing, or to re-running enumeration.
- Tier: mocked dependency (fake db_manager, fake ScoutingAgent with `start_agent` and `finish_summary`). The DB is needed only to show the count is per-target.

## create_dispatch_pentest_batch_tool -> dispatch_pentest_batch / run_one
- WHAT (state machine): For each id, assert the branch outcomes:
  - unknown id, or vector on another target -> "not found - skipped", no sub-run;
  - status other than PENDING/TESTING -> "skipped", no slot acquired;
  - TESTING with no live run -> re-dispatched (the documented resume path);
  - on success: status TESTING, assigned_run_id set, broadcast called, then a final "[status]: summary" line.
- WHAT (gap, concurrency): The same vector id passed twice in one call. `run_one` runs under `asyncio.gather`. Both coroutines can read PENDING before either writes TESTING, so the pentest runs twice on one vector. Test with a fake DB whose get awaits a gate, so both reads happen before either write.
- WHAT (lost update): `vector` is read BEFORE `acquire_agent_slot` waits. The later `update_attack_vector(vector)` writes the whole stale object, so any field changed in the meantime (result_summary, linked_vulnerability_id, description) is clobbered. Test with a fake DB that changes a field while the slot is held and then check the persisted row. Assumed: update is a full-row write.
- WHAT (escape): `get_attack_vector` (and the `str(vector.target_id)` comparison) and `acquire_agent_slot` sit OUTSIDE the `try`. A DB exception for one bad id, for example a malformed UUID that a real DB rejects, propagates out of `gather`. The comment at lines 326-332 says siblings are protected, but that is only true for exceptions raised inside the try. Test with one id whose lookup raises and check whether siblings still complete. Expect siblings to keep running un-awaited, which is the failure the comment warns about.
- WHAT (slot leak): In `finally`, `persist_run_state` and `cleanup_sub_run` run BEFORE `release_agent_slot`. If `persist_run_state` raises, the slot is never released and the original error is masked. Test with persist raising, then assert that the slot count returns to zero.
- WHAT (cancellation): A CancelledError during `_drain_sub_agent` (user stop) is not caught by `except Exception`, but `finally` must still release the slot and persist FINISHED for every sub-run. Test with a real event loop, cancelling the gather mid-batch.
- WHAT (bound): With max_concurrent_agents=N and M>N ids, the number of simultaneously active `start_agent` calls never exceeds N. Test with an asyncio barrier counter.
- WHAT (edge): `refreshed` can be None if the vector was deleted during the run, so `refreshed.status` raises AttributeError. Test with get returning None on the second read.
- WHAT (abandoned TESTING): If the sub-run ends without `report_outcome`, `agent.outcome` is None, the summary becomes "(no outcome reported)", and the vector is left TESTING. Assert this and assert that the next dispatch picks it up.
- WHAT (live-run assumption): The docstring says a TESTING vector can only be abandoned "by construction". The code never checks `assigned_run_id` liveness, so a second concurrent dispatch on the same target (or a Single Agent `start_attack_vector` on that vector) would start a second run on a live vector. Test: two concurrent dispatches for the same vector, expect exactly one sub-run. This test will fail today and documents the decision the code does not make.
- Tier: the state machine and bounds are "mocked dependency" (fake db_manager, fake PentestingAgent, stubbed run_registry slot functions). The gather races, slot leak under cancellation, and concurrency bound need "needs real I/O" (real event loop with asyncio gates, ideally with a real in-memory DB).

## create_request_report_tool -> request_report
- WHAT: Each guard, checked in order, returns its own message and does not call reporting:
  - not found or wrong target;
  - status not TESTED_VULNERABLE;
  - `linked_vulnerability_id` already set;
  - `assigned_run_id` None.
  Test each in isolation. Also test that a status mismatch takes precedence over an existing link.
- WHAT (proof gate): The only check is status. `request_report` does not verify that the assigned run's logs contain a real tool result. Test with `get_agent_logs_for_run` returning [] and a status of TESTED_VULNERABLE. Currently it proceeds to reporting with an empty transcript. Decide whether it should refuse. The gate that exists lives in pentesting's report_outcome, not here.
- WHAT (idempotency): If reporting creates the Vulnerability row and then `update_attack_vector` fails, `linked_vulnerability_id` is never stored. A retry then creates a duplicate. Test with the update raising after a successful reporting result.
- WHAT (retry after failure): When reporting returns no `created_vulnerability`, status and link are unchanged, so a retry must be allowed. Assert that.
- WHAT: Success path writes the link and broadcasts. The return string includes the name and `cvss4_score`.
- WHAT: Logs are read before reporting starts. Assert that `get_agent_logs_for_run` is called with `vector.assigned_run_id`, not with the run id of the orchestrator.
- Tier: mocked dependency (fake db_manager returning a vector and logs, fake ReportingAgent). The duplicate-report race needs "needs real I/O" or gated asyncio mocks.

---

# pentesting_tools.py

## ALLOWED_PENTEST_TOOL_NAMES / WRITER_TOOL_NAMES / READER_TOOL_NAMES (drift test only)
- WHAT: Every name in WRITER_TOOL_NAMES must match a tool the real gatherer (`build_pentesting_agent_tools`, assumed) exposes with side effects on the target. Add a new target-touching tool to agent_tools without adding it here, and this should fail.
- WHAT: `nmap_scan` must not appear in the pentesting set (scouting-only, per the file's own comment).
- WHY: A target-touching tool missing from WRITER_TOOL_NAMES bypasses the race guard and the interrupt gate. This is the one useful test for these constants. Asserting the literal set contents is tautological and should be skipped.
- Tier: pure unit, once the gatherer is imported. Mocked if the gatherer needs DB or settings.

## create_report_outcome_tool -> report_outcome
- WHAT (gate order): With has_tested False, a "vulnerable" claim is rejected by `_require_tested` before any verification or DB write. Assert the verifier mock is not called.
- WHAT (verification failure): A "vulnerable" claim where `_verify_claim_against_evidence` returns an error must leave the vector status unchanged (still TESTING) and must not enqueue new_vectors. Test with a fake verifier returning an error string.
- WHAT (verifier input): When `get_last_raw_output()` returns None, the vulnerable claim must still be rejected. Test with None.
- WHAT (no verification for other outcomes): "not_vulnerable" and "inconclusive" skip the verifier. A false "not_vulnerable" is permanent, because dispatch only picks PENDING or TESTING. Test that it is accepted with no evidence and record this as a design gap, not as a passing requirement.
- WHAT (silent success): If `get_attack_vector` returns None, the status write is skipped, but the tool still returns "Recorded outcome" and still enqueues new_vectors. Test with a None vector. The agent is told its outcome was recorded when nothing was written.
- WHAT: Empty or whitespace-only new_vectors entries are skipped. Each non-empty entry becomes a PENDING AttackVector with `discovered_by_run_id` set to this run. `on_outcome_reported` is called with (outcome, summary, new_vectors).
- WHAT: `Literal` validation runs when invoked through the tool (`ainvoke`), not when the raw coroutine is called. An invalid outcome must not reach the `_OUTCOME_TO_STATUS[outcome]` KeyError.
- Tier: mocked dependency (fake db_manager, fake `agent_tools._require_tested` and `_verify_claim_against_evidence` as injected or patched functions, stubbed run_registry). The verifier itself is an LLM call and needs a fake.

---

# reporting_tools.py

- No behavior is defined here. The file only re-exports `REPORT_VULNERABILITY_TOOL_NAME` and sets empty WRITER/INTERRUPT sets with READER = {report_vulnerability}.
- Only useful test: the reporting gatherer (`build_reporting_agent_tools`, assumed) returns a tool with that exact name. Otherwise, skip. Asserting the constants against themselves is tautological.
- Tier: pure unit.

---

# scouting_tools.py

## create_propose_attack_vector_tool -> propose_attack_vector
- WHAT: With has_tested False, return the "haven't run anything" message and make no DB calls (assert `add_attack_vector` is never called).
- WHAT: Whitespace-only entries are dropped. An all-whitespace list returns "descriptions cannot be empty." and writes nothing. A mixed list writes only the non-empty entries and reports that count.
- WHAT: Each saved vector has `discovered_by_run_id=agent_run_id`, `target_id` set, and `session_id` taken from `current_session_id_for_target`. Broadcast is called once per saved vector.
- WHAT (proof gap): The gate is "any tool call has ever happened this run" (monotonic). A description naming a service that never appeared in any scan output is still accepted. Test with a scan result that does not mention the service in the description. This documents that scouting has no evidence check, unlike pentesting's report_outcome. Expect it to pass today, so record it as a gap.
- WHY: Prevents fabricated vectors. The monotonic gate allows a single unrelated probe to unlock arbitrary proposals.
- Tier: mocked dependency (fake db_manager, stubbed broadcast). The evidence-gap test needs a fake LLM only if a verifier is added.

## create_finish_scouting_tool -> finish_scouting
- WHAT: Calling it invokes `on_finish` with the summary exactly once and returns the end-run message.
- WHY: The orchestrator relies on `agent.finish_summary` being set by this callback. A missed call leaves the summary as None.
- Tier: pure unit. Low value on its own; combine with the scouting run test in orchestrator_tools.

## Tool-name sets (drift test only)
- WHAT: `ALLOWED_PENTEST_TOOL_NAMES` must not include pentest-only tools (hydra_bruteforce, searchsploit_run, metasploit_run). Compare against the names agent_tools marks as pentest-only. Catches scouting gaining exploit tools by mistake.
- Tier: pure unit.

---

# single_agent_vector_tools.py

## create_propose_attack_vector_tool -> propose_attack_vector
- Same as scouting's propose tool: has_tested gate, empty-list rejection, whitespace filtering, and the same proof gap (no evidence check). Note the output here includes vector ids (`- {v.id}: ...`), while scouting's output does not. Test that the ids appear in the return string, since the single agent needs them for start_attack_vector.
- Tier: mocked dependency.

## create_start_attack_vector_tool -> start_attack_vector
- WHAT (happy path): PENDING vector, same target -> status becomes TESTING, persisted, broadcast, `set_current_vector_id(id)` and `clear_tested()` both called.
- WHAT: Rejected while a vector is already selected (`get_current_vector_id()` not None), with no DB call.
- WHAT: Rejected for an unknown id, a vector on another target, or a status that is not PENDING (e.g. TESTING left over from an earlier run).
- WHAT (state-transition hazard): The DB write and broadcast run BEFORE `set_current_vector_id`. If `broadcast_attack_vector` raises after `update_attack_vector` has committed, the vector sits at TESTING with no current selection. Every later start for it is refused as "not pending", and it can never be resolved in this flow. Test with broadcast raising, then call start again and assert the result. This is a real state-transition bug.
- WHAT (abandoned TESTING): A run that ends (finish_task, stop, or crash) with a vector selected leaves it TESTING. Next run, `current_vector_id` is in-memory and empty, so start refuses the vector as not PENDING. Compare with the orchestrator path, which re-dispatches TESTING. The two modes use different recovery rules for the same status. Test and record the inconsistency.
- Tier: mocked dependency for the happy path and rejections. The broadcast-failure and abandonment cases are also mocked (fake closures for get/set/clear and a raising broadcast stub).

## create_report_outcome_tool -> report_outcome
- WHAT (gate): No current selection -> "call start_attack_vector first" and no DB write. Current selection with has_tested False -> refused, no DB write, selection kept (the vector must still be resolvable later).
- WHAT (state reset): On success, `set_current_vector_id(None)` and `clear_tested()` both run, so the next vector needs a fresh tool call. The status and result_summary are written, and new_vectors are enqueued as PENDING with this run's id.
- WHAT (gap, verification): The docstring says this is "same resolution logic as pentesting_tools.create_report_outcome_tool", but this version never calls `_verify_claim_against_evidence`. A "vulnerable" claim from the single agent is accepted with no check of its raw output. This is the most important discrepancy in the file. Test: a "vulnerable" outcome with a verifier that would reject the claim. Expect it to be accepted today, which is the bug. Pentesting's version rejects it.
- WHAT (silent success): Same None-vector issue as pentesting. The tool reports success and clears the selection even when the vector was not written.
- WHAT (run does not end): After a successful call the run continues. Test that the next pending vector can be selected and that the old selection is gone.
- Tier: mocked dependency (fake db, fake closures for current id / has_tested / clear_tested, stubbed verifier). The verification gap needs a fake verifier, which is an LLM call in production.

---

# Cross-cutting findings (candidate bugs, ranked)
1. Single Agent report_outcome skips claim verification that pentesting applies to the same status transition (single_agent_vector_tools.py, report_outcome).
2. Single Agent start_attack_vector can strand a vector at TESTING if broadcast fails after the DB write (single_agent_vector_tools.py, start_attack_vector).
3. dispatch_pentest_batch: duplicate vector ids in one call run the same vector twice; stale-snapshot full-row write can clobber concurrent edits (orchestrator_tools.py, run_one).
4. dispatch_pentest_batch: pre-try DB lookups and slot acquire can abort the whole gather, leaving siblings running (orchestrator_tools.py, run_one).
5. release_agent_slot is skipped if persist_run_state raises in finally, leaking a concurrency slot (orchestrator_tools.py, dispatch finally).
6. request_report: duplicate reports possible in one turn; link write failure after reporting allows a duplicate Vulnerability; no evidence check beyond status.
7. "Not found" and "Recorded" silent success when the vector row is missing (pentesting_tools.py and single_agent_vector_tools.py report_outcome).
8. Scouting propose gate is "any tool call ever" (monotonic), with no evidence check.

# Testability blockers
- Global mutable state in run_registry (`pending_interrupts`, `pending_interrupt_tool_calls`, `stop_events`, slot counters, current session per target) and in `agent_checkpointer.checkpointer`. Tests need reset fixtures or they leak between cases.
- Tool bodies are closures returned from factories and wrapped by `@tool`. Invoke them via `ainvoke` or the `.coroutine` attribute. Consistent, but worth a shared fixture.
- Deferred imports inside tool bodies (`from ..agents import scouting_agent as scouting_mod`, and the pentesting/reporting equivalents). Tests must patch the source module attributes, not the names in the importing module, or the patch is silently ignored.
- Direct `db_manager.*` calls via `run_in_executor` with no repository seam. Tests need a fake or a real DB to exercise full-row `update_attack_vector` semantics, which the lost-update finding depends on.
- `ws_registry.send_message` and `run_registry.broadcast_attack_vector` are module-level side effects. Each test must stub them, and the broadcast-failure case needs a stub that raises.
- `_verify_claim_against_evidence` (agent_tools, not read) is almost certainly an LLM call. It needs an injectable fake or a patch point, or the pentesting and single-agent claim tests cannot run without a model.
- `common.make_guarded_tools_node` (not read) is the only enforcer of the orchestrator's writer/reader ordering rule. The sets here are inert unless that guard is tested against them. An integration test with the real guard and a fake LLM emitting a mixed turn is needed.
- Concurrency tests (gather races, concurrency bound, cancellation) need deterministic scheduling via asyncio Events/Barriers. Plain sleeps will be flaky.
- Errors are reported with `print()` (orchestrator_tools.py line 333), not a logger, so tests cannot assert on them with caplog.
- `asyncio.Event`/semaphore objects created in module-level or global registries can bind to a different event loop across pytest-asyncio tests. Create them per test.
