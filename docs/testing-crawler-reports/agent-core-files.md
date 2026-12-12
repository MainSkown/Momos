# Crawler report: `backend/src/core/agent/agent.py`, `run_registry.py`, `agent_checkpointer.py`

## Top suspected defects (verify first)

1. **Possible approval bypass on resume** (agent.py ~L1450-1462, L1618-1626). The comment says a run paused while awaiting approval re-surfaces the approval on resume. But on resume input_data is None and the loop calls self.app.astream(None, ...). If LangGraph executes the pending "tools" node when resumed from a next=("tools",) checkpoint, the gated tool runs with no approval. Not confirmed against installed LangGraph source.
2. **Dropped stream event on pause race** (agent.py ~L1483-1498). If get_event_task and stop_wait_task both complete in the same asyncio.wait, the dequeued event is discarded: not yielded, and _apply_granted_ports is not run for it.
3. **Lost enumeration facts within one turn** (agent.py L494-495). _record_enumeration does a shallow dict.update, so a second call for the same port in one tools turn overwrites the first call's fields.
4. **Gate bypass for unresolved vulnerable claims** (agent.py L514-526). _mark_vulnerability_reported pops an arbitrary set element, so reporting an unrelated, never-claimed vulnerability can clear an outstanding claim.
5. **Global slot ceiling can be exceeded** (run_registry.py L128-132). release_agent_slot clamps the per-project count at 0 but releases the global semaphore unconditionally, so a double release permanently raises the global cap.
6. **Sub-run registered in live set before a failure can leak** (run_registry.py L211-218). start_sub_run adds to live_runs_for_target before send_message; if that raises, the caller never gets the id and nothing removes it.
7. **Non-hashable leaked tool name crashes the turn** (agent.py L981-986). A leaked {"name": [...]} block makes `name not in valid_tool_names` raise TypeError inside _call_model.
8. **Possible partial side effects on tool-node exception** (agent.py L690-718). With asyncio.gather, a raising tool can coexist with sibling calls that already ran; the handler then reports all of them as failed.
9. **Possible fresh-start stall for until_vectors_checked** (agent.py L1393-1397). If attack_vectors_all_checked returns True on an empty board, the loop exits before any enumeration. Depends on db_manager, which was not read.

---

## run_registry.py

### acquire_agent_slot / release_agent_slot (L102-132)
- Per-project limit of 1 while another run holds the slot: second caller blocks until release. Pure asyncio. Why: core concurrency contract. Tier: pure unit.
- Global cap: with GLOBAL_MAX_CONCURRENT_AGENTS patched to 2 and three projects acquiring, the third blocks. _global_agent_semaphore is sized once at import, so patch the module-level semaphore, not settings. Tier: pure unit.
- Cancellation rollback: cancel a caller parked on _global_agent_semaphore.acquire() and assert _project_slot_counts[project] returns to its prior value. Why: a leaked per-project slot starves that project permanently. Tier: pure unit.
- Cancellation while waiting on _project_slot_condition.wait() leaves no count incremented. Tier: pure unit.
- max_concurrent_agents=0 clamps to 1. Tier: pure unit.
- Suspect 5: release twice with one acquire, assert the global semaphore does not exceed its initial value. Currently it would. Tier: pure unit with a fresh injected semaphore.
- Settings changed mid-flight: per-project cap read from settings per call, semaphore fixed at import; lowering GLOBAL_MAX at runtime makes them disagree. Tier: pure unit (documents inconsistency).

### persist_run_state / start_sub_run / persist_and_broadcast / broadcast_attack_vector (L135-181, L184-219, L386-436)
- agent_run_id=None routes to upsert_agent_run; a supplied id routes to save_agent_run. Assert routing, and that repeated single_agent calls do not duplicate rows. Tier: mocked dependency (fake db_manager via run_in_executor, fake ws_registry).
- session_id stamping: set current_session_for_target[target], assert it is written into rows created afterward, and None once cleared. Tier: pure unit.
- max(0, int(remaining_seconds)) with negative and fractional input. Tier: pure unit.
- Invalid UUID string in agent_run_id or parent_run_id raises before any DB call. Tier: pure unit.
- start_sub_run registers the id in live_runs_for_target after the DB insert. Race: stop_all_for_target during the DB await does not stop the new sub-run. Test with a blocking fake add_to_database. Tier: mocked dependency.
- Suspect 6: fake send_message raises; assert live_runs_for_target no longer contains the id. Tier: mocked dependency.
- Ws message is sent after DB save (ordering). Tier: mocked dependency.

### cleanup_sub_run / stop_all_for_target / stop_other_runs_for_target (L222-267)
- cleanup_sub_run is idempotent; no-op for unknown run or target. Tier: pure unit.
- Removes the target key from live_runs_for_target when the last run goes; keeps it when a sibling remains. Tier: pure unit.
- stop_other_runs_for_target identity-compares: caller's own event is not set, siblings are. Use two distinct asyncio.Event objects with equal value to catch an == regression. Tier: pure unit.
- Run in the live set without a stop_events entry is silently skipped by stop_all_for_target, so the pause is lost. Tier: pure unit (documents the window).

### render_tool_call_content / message_to_log_specs (L274-383)
- message_to_log_specs: AIMessage with reasoning_content and visible content logs only the reasoning. Verify whether dropping visible content is intended. Tier: pure unit.
- Whitespace-only content produces no "thinking" spec; an AIMessage with N tool_calls produces N "tool" specs. Tier: pure unit.
- ToolMessage from searchsploit_view with a str artifact swaps display and raw output; a non-str artifact is ignored. Tier: pure unit.
- render_tool_call_content cases: nmap (-sC flag, timing), hydra (username falls back to username_list), ssh_run with command=None, unknown tool falling through to k=v join. Tier: pure unit.
- Drift guard: bare string literals here ("propose_attack_vector", "report_outcome", ...) must equal the real .name of a tool registered by build_agent_tools. Tier: mocked dependency (real build_agent_tools with stub callbacks).

---

## agent_checkpointer.py

### setup_checkpointer / shutdown_checkpointer (L10-36)
- Calling setup_checkpointer twice: first _pool is overwritten without being closed, leaking connections. Tier: mocked dependency (monkeypatch AsyncConnectionPool and AsyncPostgresSaver).
- setup() raising after _pool.open() and after checkpointer is assigned: global checkpointer left non-None though unusable. Tier: mocked dependency.
- shutdown_checkpointer before setup, and called twice: no error, both globals reset. Tier: pure unit.
- Shutdown after failed setup closes the open pool. Tier: mocked dependency.
- Real DDL/table creation and prepare_threshold=0 behavior need a real Postgres. Tier: needs real I/O (mock cannot show tables exist).

---

## agent.py

### _mode_gate_conflict / module-level gate name sets (L110-194)
- Writer-only, reader-only, and mixed names produce the expected (writers, readers); no conflict returns an empty reader set. Tier: pure unit.
- Drift guard: _INTERRUPT_GATED_TOOL_NAMES, _ALWAYS_INTERRUPT_TOOL_NAMES, and both mode-gate sets must be subsets of real tool names. Tier: mocked dependency (real build_agent_tools with stub callbacks).
- Mixed writer+reader batch: _tools_node and start_agent's batch_will_be_rejected agree. Tier: pure unit.

### _tools_node (L651-718)
- Mixed writer+reader turn: underlying ToolNode.ainvoke is never awaited; each tool_call_id gets a ToolMessage naming both groups. Tier: mocked dependency (stub _tool_node).
- Pure reader or pure writer turn passes through to ToolNode. Tier: mocked dependency.
- Suspect 8: ainvoke raises after one of two gathered calls already ran. Assert rejection messages do not claim the executed call failed. Tier: mocked dependency (fake ToolNode with side effects).
- Wrong argument type (list for a str) yields a ToolMessage per call, not an exception. Use a real ToolNode with a real tool to reproduce binding TypeError. Tier: needs real ToolNode.
- asyncio.CancelledError is not swallowed by the except Exception. Tier: mocked dependency.

### Claim tracking: _record_attack_attempt / _mark_vulnerability_reported / _get_unresolved_vulnerable_claims_count / _mark_tested / _clear_tested / _get_vector_mode (L494-571)
- Two identical "vulnerable" entries (same target/vector, differing case/whitespace) count as 1. Tier: pure unit.
- "vulnerable" then "not_vulnerable" for the same normalized key drops the count to 0; "inconclusive" retraction does too. Tier: pure unit.
- Unknown outcome strings leave the set unchanged but still append to _pending_attack_log. Tier: pure unit.
- Suspect 4: claim A outstanding, _mark_vulnerability_reported() for unrelated vuln C, count is 0. Document gap. Tier: pure unit.
- _mark_vulnerability_reported on empty set is a no-op. Tier: pure unit.
- _clear_tested resets the flag; _get_vector_mode returns "exploiting" iff _current_attack_vector_id is not None. Tier: pure unit.

### _record_enumeration and the fold in _call_model (L494-495, L1205-1213)
- Suspect 3: two _record_enumeration calls for port "22" in one turn; second wipes the first's service field. Tier: pure unit.
- Fold merge: later entry with empty version does not clobber earlier non-empty one (the `if v` filter). Tier: pure unit.
- Buffers clear after one _call_model; second call with no new tools yields no duplicate attack_log rows. Tier: mocked dependency (fake LLM).
- Pause during agent node: buffered _pending_attack_log from a tools turn is not checkpointed; if the agent node is cancelled mid-LLM call, the entry is lost on resume (fresh Agent). Tier: needs real I/O (Postgres checkpointer).

### _recover_leaked_tool_calls (L939-1028)
- Pure unit cases:
  - Non-empty response.tool_calls returns the same object.
  - Valid leaked block in content is promoted with a "recovered-" id prefix and stripped from content.
  - Leaked block in reasoning_content is promoted; additional_kwargs updated, not replaced wholesale.
  - Unknown tool name: not promoted, replaced with "[malformed tool call removed]".
  - Malformed JSON: placeholder, not promoted.
  - Same call in content and reasoning, and repeated within one field: promoted once, both stripped.
  - arguments missing or null: args {}.
  - Suspect 7: {"name": ["run"]} raises TypeError today; expect it treated as malformed.
  - Nested braces inside arguments still parse (pattern anchors on `}\s*</tool_call>`); a `</tool_call>` substring inside an argument value breaks it. Document.
  - response.content as a list: str() repr is matched and content becomes a plain string. Likely irrelevant for Ollama.

### _fixed_overhead_tokens / _message_budget / _trim_messages_for_model (L1030-1149)
- Memoization: second call with a different first message returns the cached value. Tier: pure unit.
- _message_budget is monotonic non-increasing in tool-description size and never exceeds _MAX_MESSAGES_SENT_TO_MODEL (80). Tier: pure unit.
- _message_budget returns at least 1 when overhead exceeds the window. Docstring says it does NOT force a minimum floor, but the code applies max(1, ...). Test actual behavior and flag the mismatch. Tier: pure unit.
- len(messages) <= budget returns the same list object. Tier: pure unit.
- Kept window never starts on a ToolMessage: construct a history where the cut lands on a ToolMessage, assert the window starts on a non-ToolMessage. Tier: pure unit.
- Tail entirely ToolMessages returns [first, notice]. Tier: pure unit.
- Notice count: trimmed_count = start - 1 matches dropped messages. Tier: pure unit.
- Output length at most budget + 1 (notice does not consume budget; _call_model appends context message after). Assert the bound. Tier: pure unit.
- The `if start <= 1` branch appears unreachable (candidate_start >= 2 whenever len > budget >= 1, and start only increases). Consider deleting or testing as dead code. Tier: pure unit.

### _render_target_scope_reminder / _render_context_message (L738-937)
- _render_target_scope_reminder: empty ports list renders "not defined"; None name renders "not defined"; non-empty ports comma-joined. Tier: pure unit.
- _authorized_ports_override: [] (not None) overrides checkpointed ports and renders "not defined"; None leaves checkpoint ports. Tier: pure unit with stubbed db_manager.
- Every AttackVector status enum value appears in _STATUS_DISPLAY_ORDER; a missing one is silently dropped from the board. Tier: pure unit (enum in attack_vector_scheme, not read).
- Board ordering follows _STATUS_DISPLAY_ORDER. Tier: pure unit.
- Empty board produces the "(empty - nothing proposed yet...)" text. Tier: pure unit.
- Current vector id not in vectors renders "(not found - may have been removed)". Tier: pure unit.
- _tested_since_claim False while a vector is selected includes the "NOT yet run()" warning; True excludes it. Tier: pure unit.
- Attack log truncation: exactly 40 entries (no notice); 41 (notice says omitted=1, last 40 shown). Tier: pure unit.
- Shell-prompt warning appears only when session command is the default and _at_shell_prompt is False. Tier: pure unit.
- Non-default session command ("INSIDE telnet") branch. Tier: pure unit.
- db_manager.get_attack_vectors_for_target is called synchronously from an async path. Tier: pure unit with stub (see blocker).

### _apply_granted_ports / _set_authorized_ports (L603-649)
- _set_authorized_ports is a pure setter; override visible to _render_context_message immediately. Tier: pure unit.
- _apply_granted_ports unions with checkpoint ports, sorts, dedupes; two calls in either order converge. Tier: mocked dependency (fake app.aget_state / aupdate_state).
- Documented invariant: only called between steps. A test calling it from inside a tool coroutine should fail. Tier: needs real I/O (checkpoint ordering only meaningful with real saver).

### changeModel / OllamaResponseError retry in _call_model (L1151-1198, L1233-1288)
- changeModel(reasoning=None) passes reasoning=True to ChatOllama; reasoning=False passes False; num_ctx equals self.context_window. Use a fake ChatOllama recording kwargs. Tier: mocked dependency (monkeypatch agent.ChatOllama).
- OllamaResponseError status 400 with "does not support thinking": retried once with reasoning False; flag persists for later turns. Tier: mocked dependency.
- Second 400 on retry propagates (no loop). Tier: mocked dependency.
- Non-400 or different message re-raises without retry. Tier: mocked dependency.
- e.error is None does not crash (`or ""`). Tier: pure unit.

### _should_continue / _build_graph (L1227-1231, L720-735)
- _should_continue: "tools" for AIMessage with tool_calls; END for one without; END for trailing ToolMessage. Tier: pure unit.
- Compiled graph has interrupt_before=["tools"] and conditional edges {"tools", END}. Assert behavior via a real compiled graph with in-memory saver, not attribute inspection. Tier: mocked dependency (LangGraph in-memory saver plus fake LLM).

### start_agent: fresh vs resume branch (L1309-1345)
- Fresh start (no checkpoint): input_data contains start prompt and target scope. Tier: mocked dependency (fake app, fake kali_registry).
- Resume with finish_summary set: loop never runs, no messages yielded. Tier: mocked dependency.
- Resume restores _current_attack_vector_id, _tested_since_claim, and claims from checkpoint; missing key keeps existing instance value. Tier: mocked dependency.
- Pre-open failure is swallowed; run continues with _set_current_session(None, None). Tier: mocked dependency (fake manager whose open_session raises).

### start_agent: time budget (L1381-1408, L1456-1541, L1581-1682)
- Timer mode: duration_seconds=None never exhausts (time_left is not None guard). Verify intent. Tier: mocked dependency.
- until_vectors_checked with no safety_cap_duration: exits only on vectors all checked or stop. Assert intent. Tier: mocked dependency.
- Timer mode with duration N ends after budget spent; run_state["time_left"] written on each advance. Control time.monotonic. Tier: mocked dependency (monkeypatch agent.time.monotonic; real sleeps flaky).
- Time spent awaiting approval excluded from budget (loop_start reset). Tier: mocked dependency with controlled monotonic.

### start_agent: streaming loop and stop race (L1458-1541)
- Stop set before loop: returns without calling astream. Tier: mocked dependency.
- Stream exception surfaces to caller (not silent END). Tier: mocked dependency (fake astream raising).
- Suspect 2: stop and queue event complete in the same asyncio.wait. Assert event still yielded or applied; currently not. Tier: mocked dependency with deterministic scheduling.
- finish_summary set mid-step: stream cancelled, no extra LLM turn. Tier: mocked dependency.
- request_port_access ToolMessage with non-empty artifact triggers _apply_granted_ports once; without artifact, not at all. Tier: mocked dependency.
- AIMessage.usage_metadata["input_tokens"] yields one AgentContextUsageEvent per turn. Tier: mocked dependency.
- Suspect 1: pause while state.next == ("tools",) with approval pending; resume; assert approval re-yielded before any tool executes. Tier: mocked dependency with LangGraph in-memory saver for the transition; confirm with Postgres saver via real I/O test.
- _apply_granted_ports between-steps invariant against real Postgres. Tier: needs real I/O.

### start_agent: interrupt / approval gate (L1546-1650)
- requires_interrupt truth table, driven through the loop with fake state.next:
  - should_interrupt=False plus request_port_access interrupts.
  - should_interrupt=False plus nmap_scan does not.
  - should_interrupt=True plus a name in _INTERRUPT_GATED_TOOL_NAMES interrupts (verify whether searchsploit_search is in tool_groups.ALL_GROUPED_TOOL_NAMES).
  - Writer+reader mix suppresses interrupt even with should_interrupt=True.
  Tier: mocked dependency.
- Approve: accept(True) resumes with input_data=None; tool node runs. Tier: mocked dependency.
- Reject: aupdate_state(..., as_node="tools") receives one "User Denied" ToolMessage per tool_call_id; next step is agent. Call shape is mockable; as_node semantics need verification with in-memory saver.
- accept called twice, or after pause cancelled the future: no exception, no double-set. Tier: pure unit on the closure pattern (extract to test).
- Pause while awaiting approval: function returns, resume_future cancelled, no rejection written. Tier: mocked dependency.

### start_agent: stall recovery / nudge (L1418-1428, L1652-1680)
- Four consecutive no-tool turns produce four nudges; fifth yields "Stopping the run" AIMessage and breaks. Tier: mocked dependency (fake LLM returning plain text).
- A tool-call turn resets the counter to 0. Tier: mocked dependency.
- Nudge switches to NUDGE_MESSAGE_AFTER_CLAIM_REJECTED when the most recent ToolMessage contains CLAIM_REJECTED_MARKER, and reverts after a successful tool. Tier: mocked dependency.

---

## Testability blockers

- **Module-level mutable global state in run_registry.py** (dicts L38-78, _global_agent_semaphore L92, _project_slot_condition L99). No reset function; tests must clear by hand. The asyncio.Semaphore/Condition are created at import and bind to an event loop on first contention; with per-test loops (pytest-asyncio), a stale primitive can raise "bound to a different event loop". Add reset_for_tests() or fixtures that rebuild them.
- **Import-time sizing of the global semaphore** (run_registry.py L92). Reads settings.GLOBAL_MAX_CONCURRENT_AGENTS once at import; settings monkeypatch after import has no effect. Tests must patch the module attribute directly.
- **Eager imports with unverified side effects.** agent.py imports db_manager, settings, kali_registry, ollama/langchain_ollama at module load; agent_checkpointer.py imports settings at load. The files read do not show whether these open connections or create engines at import; check db_manager and kali_integration before writing tests.
- **Hardwired LLM construction** (agent.py L1270-1288). changeModel constructs ChatOllama directly; tests must monkeypatch src.core.agent.agent.ChatOllama. No factory parameter. Agent.__init__ calls changeModel, so every construction goes through it.
- **Positional wiring of 25 callbacks** (agent.py L461-485). build_agent_tools is called positionally with bound methods; a swapped pair (e.g. the two current-vector getter/setter) would not fail at construction. A wiring test can assert call order by parameter name.
- **Blocking synchronous DB calls on the event loop.** db_manager.get_attack_vectors_for_target (L796) runs inside async _call_model; attack_vectors_all_checked (L1394) runs every while iteration without run_in_executor. Tests can stub them, but production blocks the loop, and there is no seam to inject an async DB layer.
- **Global singletons with no injection seam.** kali_registry.get_manager (L1351), db_manager.*, and ws_registry.send_message are module globals; tests must monkeypatch agent.kali_registry, agent.db_manager, and the ws_registry import in run_registry.
- **Wall-clock time** (agent.py L1456, 1581, 1599, 1634, 1681). time.monotonic() is called directly in start_agent with no clock injection. Budget tests need monkeypatch of src.core.agent.agent.time.monotonic; real sleeps would be slow and flaky.
- **Randomness** (agent.py L1001 uuid.uuid4(), run_registry.py L157, L201). Assert the "recovered-" prefix and UUID shape, not exact values.
- **start_agent is a ~390-line generator** (L1291-1682) mixing stream plumbing, time budget, approval, and nudge logic. Extract the pure decisions (requires_interrupt, nudge selection, time-budget exhaustion) into small functions. The stream race (suspect 2) can only be tested with deterministic scheduling of a fake astream.
- **Pending-state buffers are instance-only** (_pending_enumeration, _pending_attack_log, _last_raw_output). Not checkpointed, so a pause between a tools turn and the next agent turn loses them. This is a design gap, not just a test blocker.
- **Postgres-only behavior** (agent_checkpointer.py setup(), checkpoint ordering for aupdate_state and _apply_granted_ports) cannot be faithfully mocked; those tests need a real Postgres. LangGraph's in-memory saver is sufficient for pure state-machine transitions with a fake LLM.
