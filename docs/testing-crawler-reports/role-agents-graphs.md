# Crawler report: `backend/src/core/agent/roles/common.py` + `roles/agents/*.py`

All five files read in full (`roles/common.py`, `roles/agents/orchestrator_agent.py`, `pentesting_agent.py`, `reporting_agent.py`, `scouting_agent.py`). One grep (read-only) confirmed that `_pending_proposed_vectors` has no writer anywhere under `backend/src` (finding 2 below).

## Highest-value findings (verify each with a failing test before fixing)

1. **Finish state is checkpointed only by the agent node, but the loop exits mid-turn.** `common.run_graph_loop` defaults to `check_done_mid_turn=True`, so pentesting, scouting and reporting return right after the tools node sets `finish_summary`. The agent node that would persist `finish_summary` never runs. On re-entry, `start_agent` does `existing_state.values.get("finish_summary", ...)`, which reads the stale `None` and runs another LLM turn. Same pattern for scouting's `finish_scouting`. Orchestrator `scouting_done` has a smaller window: a crash between the tools node and the next agent node resets it to False.
2. **Scouting proposed-vectors path is dead.** `scouting_agent.py` initialises `_pending_proposed_vectors` (line 79) and drains it in `_call_model` (lines 217-218). `build_scouting_agent_tools` receives no callback that appends to it, and nothing else in `src` writes it. The "Attack vectors already proposed - don't repeat these" block therefore never renders.
3. **Orchestrator `until_vectors_checked` can run unbounded.** `start_agent` passes no `max_turns`. In that mode `_time_budget_exhausted` returns False when `safety_cap` is None, so only `stop_event` ends the run. If `duration_seconds` is None, `time_left` stays None and the safety cap is silently ignored.
4. **Reporting's `requires_interrupt` is hardcoded `return False`.** Scouting and pentesting derive it from `turn_conflict` and the tool-name sets. If a writer is ever added to `reporting_tools.WRITER_TOOL_NAMES`, reporting still never interrupts.
5. **Pentesting `_has_real_action` is instance-only, not checkpointed.** A fresh instance resuming a run refuses `report_outcome` until a new real action runs. This fails closed, but the context message then wrongly says "You have NOT yet run anything".
6. **Reporting transcript cap drops the tail.** `_render_transcript` truncates at 40000 chars with no tail preservation. The final successful proof is usually last, so it is the most likely to be cut.
7. **Token trimmer counts a message as 250 tokens regardless of length.** One 20k-char ToolMessage is not trimmed. `start <= 1` in `trim_messages_for_model` is unreachable (candidate_start is at least 2 when `len > budget`).

---

## roles/common.py

### turn_conflict (pure unit)
- Writer-only turn returns `(writers, set())`; reader-only returns `(set(), set())`; empty input returns `(set(), set())`. Only mixed turns return a non-empty readers set.
  - Why: every caller uses `if readers:` as the reject signal, so a wrong empty/non-empty split silently changes whether the guard fires.
- Edge: a tool name present in BOTH writer and reader sets. This yields a conflict on a single call and rejects the whole turn.
  - Why: a misclassified tool would reject its own turn; this pins the failure mode so the set-overlap case is caught by a test, not production.

### make_guarded_tools_node (mocked dependency: fake ToolNode with an `ainvoke` spy)
- Mixed turn (one writer + one reader): the inner ToolNode is NOT invoked. Every `tool_call` gets a ToolMessage with matching `tool_call_id` and `name`. Writers and readers are listed sorted in the content.
  - Why: this is the race-rejection contract. Without it a stale reader runs concurrently with the writer.
- Mixed turn with multiple writers and multiple readers: same rejection, names in sorted order.
- Writer-only turn and reader-only turn: ToolNode is invoked exactly once with the original state.
  - Why: a guard that over-rejects breaks every normal single-tool turn.
- Two writers in one turn (no reader): ALLOWED. Pin this as current behavior.
  - Why: writer-vs-writer is not guarded. Two `run()` calls in one turn can share a Kali session. This is a known gap, not a bug the code claims to fix.
- Mixed turn where the reader is a tool name in NEITHER set (unclassified, e.g. a state-dependent tool missing from READER_TOOL_NAMES): ALLOWED.
  - Why: the guard is only as good as the classification sets. A test that asserts every bound tool is in exactly one set (or an explicit neutral list) catches new tools added without classification. This is a registry-completeness test, not a tautology.
- Tool call with a hallucinated name plus a writer: not in the sets, so it is not treated as a reader.
  - Why: a hallucinated name must not cause spurious rejection of a legitimate writer.
- ToolNode raises: every tool_call in the turn gets a "Tool call failed: ..." ToolMessage; the exception does not escape.
  - Why: a crash here would kill the whole run. Note that writers that already ran may be retried by the model (non-idempotent double execution). Pin the message and document the risk.
- `asyncio.CancelledError` (a BaseException) raised inside ToolNode must propagate, not be converted to a ToolMessage.
  - Why: `except Exception` must not swallow cancellation, or pause/stop stops working.
- Tool call dict missing or `None` for `id`: the rejection/except path indexes `tc["id"]` and can raise KeyError or create a ToolMessage with a None id.
  - Why: must verify against the installed langchain_ollama id behaviour; a KeyError here would escape the guard. Tier: mocked dependency.
- Interaction: a rejected turn containing `request_port_access` must NOT apply the port grant. Rejection ToolMessages carry `artifact=None`, so `on_tool_message` must be a no-op for them.
  - Why: prevents a granted-port side effect from a rejected call. Tier: mocked dependency.

### trim_messages_for_model / _message_budget / _fixed_overhead_tokens (pure unit)
- `len(messages) <= budget`: returns the identical list object (not a copy).
- Trimmed result equals `[messages[0], notice] + recent`, where `recent` never starts with a ToolMessage. Include a case where the candidate start lands on a run of consecutive ToolMessages and the start advances past all of them.
  - Why: an orphaned ToolMessage makes the provider reject the request.
- All non-first messages are ToolMessages, so `start >= len`: returns `[first, notice]`. Check the notice count is `len(messages) - 1`.
- Notice count in the normal trim is `start - 1`. Verify off-by-one with an exact count.
- `context_window` smaller than fixed overhead: budget clamps to 1, does not go negative.
- A 20,000-char ToolMessage in a short history is NOT trimmed (counted as one message). Pin this as a documented limitation, since it lets the prompt overflow num_ctx.
- A first message (starting prompt) alone larger than `context_window` (reporting's prompt embeds up to 40000 chars): output is unchanged and nothing is dropped. Pin the silent-truncation risk; Ollama truncates the start of the prompt without warning.
- `_fixed_overhead_tokens` with list-typed `content`: `str()` of the list counts the repr, not the text. Verify the estimate is not wildly off.
- `_message_budget`: result always in [1, 80].

### render_target_prompt (pure unit)
- Each `{{name}}`, `{{description}}`, `{{ipv4}}`, `{{ipv6}}`, `{{ports}}` placeholder replaced; None/empty fields become "Not defined"; empty ports list becomes "Not defined".
- `attack_vector=None` leaves a literal `{{attack_vector}}` in the output. Pin it.
- Replacement order means a target `name` containing "{{ports}}" gets substituted by the later ports replacement. Low severity; pin it.

### render_target_scope_reminder (pure unit)
- Falsy or empty scope returns "". `ports=[]` and missing `ports` both render "not defined". Integer `0` renders "0", not "not defined".

### resolve_model_capabilities (mocked dependency: `ollama_manager.get_model_capabilities`, monkeypatched `core_settings.DEFAULT_MAX_CONTEXT_WINDOW`)
- Success clamps `context_window` to `min(model_ctx, ceiling)`.
- Override `0` is treated as unset (falls back to the system default). Pin this.
- Lookup raising a generic Exception, or returning a dict missing `"thinking"`: returns `(None, 2048)`.
- `asyncio.CancelledError` propagates (not swallowed by the broad except).

### run_graph_loop (mocked dependency: fake compiled graph or fake LLM; `MemorySaver` works as the checkpointer; use a small BaseChatModel subclass whose `bind_tools` returns self, since FakeMessagesListChatModel lacks bind_tools)
- `stop_event` set before entry: no astream call. `is_done()` True before entry: returns immediately.
- `max_turns=N`: exactly N agent turns, then a "Stopping the run" AIMessage is yielded.
- No-tool-call streak: 5 consecutive no-tool turns stop the run. 4 no-tool turns, then a tool turn, then 4 more must NOT stop it (counter reset).
- `check_done_mid_turn=True`: when `is_done()` flips inside the tools node, the loop returns BEFORE the next agent node (count LLM calls). With `False`, exactly one more agent turn occurs. This is the central contract separating orchestrator from sub-roles.
- `requires_interrupt` True: yields `{"kind": "interrupt", "accept", "tool_calls"}`. `accept(False)` inserts one denial ToolMessage per tool_call with matching ids, then continues. `accept(True)` runs the tools node.
- Stop fired during a pending approval: returns without resolving; checkpoint `next == ("tools",)`; resuming re-yields the same interrupt.
- `on_tool_message` is awaited once per ToolMessage, including rejection and denial ToolMessages.
- Usage metadata yields a `context_usage` dict only when `input_tokens` is not None.
- A stream exception is re-raised out of the generator (not silently dropped), and the stream task is cancelled.
- Time budget (patch `time.monotonic`; the inline `import time as _time` resolves attribute lookup at call time, so the patch works but is global):
  - Timer mode: `time_left` counts down; `<= 0` stops; the exhausted branch calls `run_registry.stop_other_runs_for_target(target_id, stop_event)` only when `target_id` is given.
  - Time spent awaiting approval is NOT charged against `time_left`.
  - Until mode with `safety_cap=None`: never exhausts. With `duration_seconds=None`: safety cap silently ignored (finding 3).
  - Until mode counts UP and stops at `>= safety_cap`.
  - Why: each is a budget-accounting regression the pipeline timer would show to users.
- `stop_other_runs_for_target` must not set the loop's own stop_event (the docstring claims this). That guarantee lives in `run_registry.py` line 253. Needs a real or stubbed registry to verify. Tier: needs real run_registry.

---

## roles/agents/orchestrator_agent.py

### OrchestratorAgent._is_done (mocked dependency: `db_manager.get_attack_vectors_for_target`, `run_registry.current_session_id_for_target`)
- `_scouting_done` False: returns False even with an empty board.
- Any PENDING or TESTING vector: returns False. A lingering TESTING must count as NOT done (abandoned sub-run).
- All vectors terminal, but a TESTED_VULNERABLE with `linked_vulnerability_id is None`: returns False. All reported: returns True.
  - Why: this is the condition that stops the run before request_report can fire. A regression here loses confirmed findings.
- Empty board with scouting done: returns True (boundary).
- Re-checking `is_done` between turns must reflect a board update made in the same tools node. Use a fake DB whose contents change.

### OrchestratorAgent._render_context_message (mocked dependency: DB + run_registry)
- Groups by status in `_STATUS_DISPLAY_ORDER`; `[reported]` tag appears iff `linked_vulnerability_id` is set.
- Empty board: "(empty - nothing proposed yet)".
- `_scouting_done` False: shows "Call run_scouting() first"; True: shows the dispatch/request_report instruction. Pin both branches.
- Why: the orchestrator's next action comes from this string alone.

### OrchestratorAgent._call_model / state persistence (mocked dependency: fake LLM + MemorySaver)
- After `run_scouting` sets `_scouting_done` in the tools node, the next agent node writes `scouting_done=True` into the checkpoint.
- Resume in a fresh instance after the tools node ran but before the agent node: checkpoint says False, so the reminder re-asks for run_scouting. Pin this stale-window behavior (finding 1). Tier: mocked dependency.

### OrchestratorAgent.start_agent / requires_interrupt
- `requires_interrupt` is always False: no interrupt is ever yielded even when the tool set is non-empty. Pin this.
- `input_data` is None when a checkpoint exists, and seeded `scouting_done=False` otherwise.
- `check_done_mid_turn=False`: after `dispatch_pentest_batch` resolves every vector to terminal, the orchestrator still gets one more turn to call `request_report`. This is the key contract test. Tier: mocked dependency (fake LLM whose turn 2 calls request_report).

---

## roles/agents/pentesting_agent.py

### PentestingAgent._has_tested / _mark_tested / report_outcome gate (pure unit on the methods)
- `_has_tested` is False initially and True after `_mark_tested`; never reset.
- Fresh instance resuming a checkpoint that already contains a real action: `_has_tested` is False (finding 5). Pin the fail-closed behavior and the misleading "NOT yet run anything" context line.

### PentestingAgent._on_outcome_reported / _render_context_message (pure unit)
- After `_on_outcome_reported`, `finish_summary` equals the summary and `outcome` holds the three keys.
- Scope override: `_authorized_ports_override` set replaces `target_scope["ports"]` in the reminder. Verify that a grant applied via `_apply_granted_ports` (state only, not the override) is still visible when an override exists. Two sources of truth; this may hide a grant.
- `_has_real_action` False adds the "report_outcome will be refused" line. `_current_session_name` None omits the terminal block. `_at_shell_prompt` False adds the "exit it first" line only when a session exists.

### PentestingAgent._apply_granted_ports (mocked dependency: real MemorySaver-backed graph, or mocked `aget_state`/`aupdate_state`)
- Merges granted ports with existing ones: sorted, deduplicated, no existing port dropped.
- Empty grant list leaves ports unchanged.
- Why: the scope written here is the one that authorizes the target.

### PentestingAgent.start_agent (needs `allow_shell=False` or a mocked `kali_registry.get_manager`)
- `allow_shell=True`, `manager.open_session` raising: the failure is printed and not raised; `_current_session_name` is None.
- Existing checkpoint: `finish_summary` is restored from the checkpoint, including the stale-None case (finding 1). Pin the re-entry-after-finish behavior: a completed run re-entered must not run another LLM turn.
- `is_done` only after `finish_summary` is set via `report_outcome`. A refused report_outcome (before any action) must NOT end the run.

### PentestingAgent._call_model enumeration buffer
- `_pending_enumeration` is cleared every agent turn. Pin: enumeration recorded in the tools node is discarded at the next agent turn (intentional, per the code comment).

---

## roles/agents/reporting_agent.py

### _render_transcript (pure unit)
- Thinking entries are skipped entirely.
- A log with no `tool_name` renders `[TOOL CALL]` or `[RESULT]` without a name suffix. Unknown `type` falls to RESULT.
- `raw_output` exactly 3000 chars: NOT truncated. 3001 chars: truncated, with the "[...truncated here...]" marker appended.
- Total transcript exactly 40000 chars: NOT truncated. 40001: truncated, with the omitted count equal to `len(transcript) - 40000`. Off-by-one check.
- Empty logs, or only thinking entries: returns "(no log entries found for this run)".
- Why: a transcript that is truncated without the marker tells the reporting model nothing was lost.
- Tail-drop (finding 6): transcript exceeding 40000 chars must still contain the final tool result. Currently it does not. Pin the current behavior and flag it as a likely defect.

### ReportingAgent (mocked dependency: fake LLM, MemorySaver)
- `requires_interrupt` always False (finding 4). Pin it.
- `_has_tested` always True; `_clear_tested` is a no-op. Pin with the note that the gate is open from turn 1, even with an empty transcript. The model can then call report_vulnerability from nothing; nothing in the role prevents it.
- `_on_reported` sets `finish_summary` with the CVSS score; `is_done` flips; the mid-turn exit applies (same stale-checkpoint pattern as finding 1).
- `max_turns=6`: reaching the limit yields the stop AIMessage without persisting it into state.
- Initial state message contains the start prompt followed by the full transcript (check the concatenation format).

---

## roles/agents/scouting_agent.py

### ScoutingAgent._call_model enumeration merge (pure unit on the merge logic; mocked LLM for the full node)
- A later fact with an empty or falsy value (`""`, `None`, `0`) does NOT erase earlier data for that port. A non-empty later value overrides.
  - Why: a second scan returning a blank version would otherwise wipe the version learned earlier.
- A port appearing for the first time is created with the given fields only (no stale keys).
- Enumeration is written to state only in the agent node. Pin the same mid-turn-exit caveat for `finish_scouting` (finding 1).

### ScoutingAgent._render_context_message (pure unit)
- Enumeration lines sorted by port. Keys are strings, so `sorted` gives lexicographic order (`"10" < "2"`). Pin as cosmetic.
- `service` and `version` joined with a space; both empty gives `- <port>`; `notes` appended in parentheses.
- Proposed vectors: only the last 40 are shown (`[-40:]`). Test with 41 proposals: the first is dropped. This is a real dedupe gap, because the model can re-propose it. Note it is only reachable if finding 2 is fixed.
- Proposed block is absent when both enumeration and proposed_vectors are empty. Note finding 2: `proposed_vectors` is always empty today, so the block never appears.

### ScoutingAgent.requires_interrupt (pure unit on the closure, or via `start_agent` with a fake app)
- Writer + reader in the same turn: False (the guard will reject).
- Writer only, `should_interrupt=False`, gated tool: False. Same with `should_interrupt=True`: True.
- ALWAYS_INTERRUPT tool with `should_interrupt=False`: True.
- ALWAYS_INTERRUPT tool in a mixed turn: False. The guard rejects the whole turn, so the always-interrupt tool never executes. Pin this: it is safe only because of the guard.
- Reader only: False.

### ScoutingAgent.start_agent (needs `allow_shell=False` or mocked kali_registry)
- Same finish-state re-entry test as pentesting: finish_summary is restored from the checkpoint and a completed run must not run again.
- `_has_real_action` is not checkpointed (same as pentesting).

---

## Testability blockers

- **ChatOllama is constructed directly inside each role's `changeModel`** (called from `__init__`). There is no LLM factory parameter. Tests must patch the name in each role module (e.g. `src.core.agent.roles.agents.scouting_agent.ChatOllama`) or call `changeModel` after construction to swap `llm_with_tools`. Hard dependency, no constructor override.
- **Module-level imports of real infrastructure**: orchestrator imports `db_manager` and `settings` from `src.core`; pentesting and scouting import `kali_registry` from `src.core.kali_integration`; all four import `AsyncPostgresSaver` at module scope. I did not read `db_manager` or `kali_integration`, so I cannot confirm whether they open connections at import time. If they do, the role modules are not importable in unit tests without a DB. Verify before writing tests.
- **Orchestrator reads the DB and a global registry directly** in `_render_context_message` and `_is_done` (`db_manager.get_attack_vectors_for_target`, `run_registry.current_session_id_for_target`). No injection seam; every test must monkeypatch module attributes.
- **`run_registry.stop_other_runs_for_target`** is a global function called from `run_graph_loop`. The "does not set our own stop_event" guarantee cannot be verified without the real registry.
- **`time.monotonic` is read inline** (`import time as _time` inside `run_graph_loop`). No clock parameter. Patchable but global, so tests must restore it.
- **`kali_registry.get_manager` and `open_session`** are awaited in pentesting and scouting `start_agent` whenever `allow_shell` is True (the default). Tests must pass `allow_shell=False` or mock the registry.
- **`ollama_manager.get_model_capabilities`** performs a network lookup inside `resolve_model_capabilities`. Needs mocking.
- **Positive seams**: the checkpointer is injected into every constructor (MemorySaver works at runtime despite the `AsyncPostgresSaver` annotation); reporting takes `pentesting_logs` as a plain list; `trim_messages_for_model`, `render_target_prompt`, `render_target_scope_reminder`, `turn_conflict` and `_render_transcript` are pure functions. No real wall-clock or randomness dependency in these units beyond `time.monotonic`.
- **Not read (out of scope)**: `agent_tools.py`, `orchestrator_tools.py`, `pentesting_tools.py`, `scouting_tools.py`, `reporting_tools.py` and `db_manager`. The WRITER/READER set contents and whether `request_port_access` is classified as a reader are unverified here. Finding 1's exact mechanics assume the installed LangGraph checkpoints the tools-node update before the stream is cancelled; confirm with a test.
