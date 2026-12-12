# Crawler report: `backend/src/core/kali_integration/kali_session.py`, `kali_user.py`, `kali_registry.py`

Files read in full: `kali_session.py` (137 lines), `kali_user.py` (470 lines), `kali_registry.py` (110 lines).

**Scope gap up front:** kali_session.py contains no functions. It holds constants, `KaliSessionError`, and the `KaliSession` dataclass. The read-window, idle-sweep, and per-target session-cap *enforcement* is in `kali_manager.py` (`KaliManger`), covered in its own crawler report. Everything below about read windows, idle timeouts, and the cap is limited to what these three files define or document.

Tier key: **PU** = pure unit, **MD** = mocked dependency (fake manager/socket/ws), **RIO** = needs real I/O or real time.

---

## kali_session.py

### Constants (MAX_READ_WINDOW_SECONDS, SESSION_IDLE_TIMEOUT_SECONDS, SESSION_SWEEP_INTERVAL_SECONDS, MAX_SESSIONS_PER_TARGET)
These are not logic, but they encode documented invariants. Test them only as *boundary behavior of the consumer*, not as "constant equals 1800" (that would be tautological).
- Read window boundary: a requested wait of exactly `MAX_READ_WINDOW_SECONDS` (1800) is accepted, and 1801 is clamped or rejected per the consumer's contract. Why: the comment says a command must get its full uninterrupted quiet window, so an off-by-one that cuts the window short reintroduces the nmap-truncation bug the comment describes. Tier: **MD** for the consumer (fake clock or fake socket); the boundary itself needs no real time.
- Idle timeout boundary: a session idle for `SESSION_IDLE_TIMEOUT_SECONDS - 1` survives a sweep, and one idle for `SESSION_IDLE_TIMEOUT_SECONDS` plus one sweep interval is reaped. Why: the sweep runs every 60s, so the effective idle expiry can be up to 60s late. A test that assumes exact expiry at 1200s will be flaky or wrong. Tier: **RIO** for true timing, or **MD** with an injected clock (see blockers).
- Idle reset semantics: a read or write resets `last_activity`, and data arriving does not. Test that a poll with no data still prevents reaping, and that a socket receive with data does not change the idle clock if the implementation is consistent with the comment. Why: the comment is explicit that the timer guards abandoned sessions and not slow targets. Regressing this either kills slow-but-live sessions or never reaps dead ones. Tier: **MD** (fake socket plus injected clock).
- Session cap: 5 sessions per target. Test that the 6th `open_session` on the same target fails with `KaliSessionError`, and that 5 concurrent opens (`asyncio.gather`) yield exactly 5 successes and 0 over-limit. Why: the check-then-insert race is the classic way to exceed a cap. Tier: **MD** (fake socket factory). Concurrency needs a real event loop, but not real sockets.
- Cap scope: console sessions for both `root` and `momos` share `CONSOLE_TARGET_ID`, so the 5-slot cap is shared across both users. Test that 3 root plus 3 momos sessions yields a rejection on the 6th. Why: the comment says the cap is per target, and the console deliberately uses one namespace. A regression that split namespaces would silently double capacity. Tier: **MD**.
- Per-target isolation: a cap hit on target A does not block target B. Tier: **MD**.

### KaliSession dataclass (defaults and state flags)
- `created_at` and `last_activity` default to `time.monotonic` via `default_factory`. Test that two sessions created in sequence have non-decreasing `created_at`, and that `last_activity` starts equal to `created_at`. Why: a regression that sets `last_activity` to `0.0` would reap every session on the first sweep. Tier: **PU**. Note that this is only verifiable with a real monotonic clock, so a test that *controls* time cannot patch it (see blockers).
- `io_lock` default: each session gets its own `asyncio.Lock`, and two sessions do not share one. Why: sharing would serialize all sessions, which the comment explicitly forbids. Tier: **PU**.
- `at_shell_prompt`, `confusion_streak`, `had_prior_io`, `ftp_passive`, and `active_program` document state-machine invariants that are enforced in `KaliManger._session_io`, not in this file:
  - `confusion_streak` resets to 0 whenever `at_shell_prompt` returns to True. Why: a stale streak would sever a later productive program.
  - The first `_session_io` call on a freshly opened non-bash session must not retag `active_program`. Why: the comment documents a production bug where `ftp` got retagged `passive`, which disabled confusion detection for that session.
  - `ftp_passive` toggles exactly once per session. Why: the comment describes a hang that returns if the flag is not persisted on the session object.
  Tier: **MD** for the state transitions, but they live in `kali_manager.py`. These are flagged here because the field comments describe them.
- `closed` / `close_reason`: close is idempotent and `close_reason` is set once on first close. Tier: **MD**, and the close logic is outside this file.

### KaliSessionError
- Only raised as a `RuntimeError` subclass. The hook in kali_user.py catches only this type, so any other exception from the session path escapes the handler with no response to the frontend (see kali_user.py below). Tier: **PU** to assert the class hierarchy, but the real test is the handler behavior in kali_user.py.

---

## kali_user.py

### `KaliUserRegistry.create_user` and `_create_user`
- **Double creation for one project.** Calling `create_user(project_id)` twice (no dedupe check) starts two `KaliUser.create` tasks. Each `KaliUser.create` calls `ws_registry.add_hook` three times and overwrites `manager.session_closed_notifier`. Expected: one active user per project, or an explicit rejection. Why: each extra instance doubles hook registration, so every console command could execute twice (each hook's `_check_project` passes for the same project), and only the last instance gets close notifications. Verify `add_hook` semantics first (not verified here). Tier: **MD** (fake `ws_registry`, fake `KaliManger`).
- **Failure path leaves no residue.** When `KaliUser.create` raises, `pending_users` must no longer contain the client_id, `clear_build_status` must run, and exactly one `CreatedKaliUserMessage` with an error must be sent. Why: the existing comment says this path exists so the frontend does not wait forever. Tier: **MD**.
- **BaseException in the background task.** `asyncio.create_task` runs `_create_user`. The `except Exception` does not catch `CancelledError` (BaseException). A cancelled task leaves `pending_users` stuck forever, with no error message to the frontend. Test by cancelling the task mid-create and asserting the pending entry is cleared. Tier: **MD**.
- **Task reference retention.** `create_user` does `asyncio.create_task(...)` without storing the handle, and the asyncio docs warn that tasks without a retained reference can be garbage-collected mid-run. Test by forcing `gc.collect()` during a slow `KaliUser.create` and asserting completion. Tier: **MD** (fake slow create using an `asyncio.Event`).
- **Success path ordering.** `active_users.append` runs before `pending_users.pop`, with no await in between. Test that `get_client_for_project` never reports neither-active-nor-pending during the transition. Why: a window where the project appears to have no Kali instance would make a concurrent caller spawn a second one. Tier: **MD**. The ordering holds under a single-threaded loop, so the test documents the invariant rather than finding a live race.
- **Broadcast failure after registration.** If `ws_registry.send_message` raises after `active_users.append`, the user stays active, but the frontend never learns of it. Test that a subsequent `get_client_for_project` still returns the active client. Tier: **MD**.

### `KaliUserRegistry.get_client_for_project` / `get_active_user_for_project`
- Active takes precedence over pending for the same project. Test with one active and one pending for the same project_id, and assert the active client_id is returned with `pending=False`. Tier: **PU** (construct the registry object directly and populate its lists).
- Unknown project returns None. Tier: **PU**.
- Two active users for the same project (produced by the double-creation bug above): `next(...)` returns the first, silently. Test that this state is either prevented or detected. Tier: **PU**.

### `KaliUser.create` (classmethod)
- `on_stage` closure: it runs on the executor thread, calls `set_build_stage(..., target_id=None)`, and posts to the loop via `run_coroutine_threadsafe`. Test that a stage callback invoked from a worker thread (not the loop thread) results in the websocket send being scheduled on the loop, and that the build status is updated before the send. Tier: **MD** (real thread, fake ws). This is a genuine thread boundary, so a fake that runs synchronously would miss the threading bug.
- `target_id=None` clobbers an agent-run build status. If an agent build set `target_id=T` and the console's `on_stage` (or any caller) overwrites with `None`, the agent UI loses its target association. Test by setting the status to `(stage, T)` and then invoking `on_stage`, asserting `target_id` is preserved. Tier: **PU** if `set_build_stage` is exercised directly; the closure itself is **MD**.
- `on_stage` is ignored for the second caller. `KaliRegistry.get_manager` only passes `on_stage` to `manager.start` on first construction. A concurrent second caller's `on_stage` is silently dropped. Test that a second concurrent `KaliUser.create` does not raise and that its stage messages are not expected. Tier: **MD**.
- Raise on missing manager: `get_manager` returning a falsy value must raise `RuntimeError` and must not register hooks. Test that `add_hook` is not called when the manager is missing. Tier: **MD**.

### `KaliUser._check_project`
- Mismatched project_id raises `RuntimeError` inside the hook. Test that the hook does not send any response and that the exception propagates to the dispatcher. Why: it is a silent drop from the frontend's point of view. Tier: **MD**.

### `KaliUser._notify_session_closed`
- Non-console target returns without a message. Test with `target_id="<uuid>"` and assert no `ConsoleSessionClosedMessage`. Tier: **MD**.
- Console session close triggers exactly one `ConsoleSessionClosedMessage`. Test the path where the idle sweep closes a console session. Tier: **MD**.

### `KaliUser.create_session`
- Name uniqueness and numbering: concurrent `create_session` calls for the same user (`asyncio.gather`) must yield distinct names, and numbers must never be reused after close. Why: the docstring makes this a hard guarantee. Tier: **MD** (fake manager with `next_session_number` that awaits between reads).
- Failed `open_session` consumes a number without creating a session. Test that the next successful session gets the following number and there is no duplicate name. Tier: **MD**.
- Drain failure cleanup: if `run_in_session` raises, `close_session(force=True)` must be called and the original exception re-raised. Test with a fake manager where `run_in_session` raises. Tier: **MD**.
- Cleanup masking: if `close_session` itself raises inside the `except` branch, the original drain exception is replaced. Test that the original error is what reaches the caller, or document the current behavior. Tier: **MD**.
- Drain timing: `run_in_session(..., wait_seconds=3)` is a real wait in production. Test that the drain uses exactly `CONSOLE_SESSION_OPEN_READ_SECONDS` (patch the module constant, do not sleep). Tier: **MD**. A real-time drain test would be **RIO** and slow.

### `KaliUser.close_session` / `list_sessions`
- Always `force=True`. Test that the manager's `close_session` receives `force=True`. Tier: **MD**.
- Return value: `close_session` returns `bool`, and the hook ignores it. Test that closing an unknown session name still emits `ConsoleSessionClosedMessage`, and decide whether that is intended. Tier: **MD**.

### `KaliUser._create_session_hook`
- Only `KaliSessionError` is caught. Any other exception (for example a Docker exec failure) propagates with no `ConsoleSessionCreatedMessage`, so the frontend waits forever. Test by making the fake manager raise `OSError` and asserting an error message is still sent. Tier: **MD**. Expected to fail today, so it documents a real gap.
- Cap enforcement reaches the user: a 6th console session produces `ConsoleSessionCreatedMessage` with `error.code == "SessionError"`. Test end to end with a fake manager that raises `KaliSessionError` on the 6th open. Tier: **MD**.

### `KaliUser._close_session_hook`
- Sends exactly one `ConsoleSessionClosedMessage` for an explicit close. But `_notify_session_closed` (the manager's notifier) may also fire on the same close, which would produce two closed messages. Test with a fake manager that invokes the notifier on close, and assert exactly one message reaches the frontend. Tier: **MD**. Depends on whether `kali_manager.py` fires the notifier on explicit close (not verified here).

### `KaliUser._send_command_hook`
- `exit` handling: `message.command.strip() == "exit"` closes the session. Test `"exit"`, `"  exit  "`, and `"exit 0"` (the last should be sent to the shell, not closed, under the current logic). Also test `"EXIT"` (case). Tier: **PU** if extracted; **MD** as written.
- Exception from `run_in_session` produces a `ReceiveCommandOutputMessage` with `CommandError` and empty output. Test that the error path does not also send output. Tier: **MD**.
- `_strip_terminal_control_sequences` runs outside the `try`. If it raised, no response would be sent. Low likelihood, but the pure function should be fuzzed (see below). Tier: **MD** for the handler.

### `_strip_echoed_command(text, sent_command)` (module-level, pure)
- First line equals the sent command: strip it, and return `""` when there is no trailing newline. Test both `"ls"` and `"ls\nfile"`. Tier: **PU**.
- First line only *contains* the command (for example `"ls -la"` when sent `"ls"`): must not strip. Test. Tier: **PU**.
- Leading or trailing whitespace on the sent command is stripped before comparison. Test `"  ls  "`. Tier: **PU**.
- Empty sent command returns text unchanged. Tier: **PU**.
- Command echo arriving after an unrelated prompt line: the function only looks at the first line. Test that a multi-line first-line-prompt case is not mis-stripped. Tier: **PU**.

### `_strip_terminal_control_sequences(text, sent_command)` (module-level, pure)
- CRLF and bare CR normalize to LF before pattern matching. Test `"a\r\nb\r\n"` and `"a\rb"`. Tier: **PU**.
- OSC sequences are stripped (`\x1b]0;title\x07`), and an OSC terminated by ST (`\x1b\\`) is also stripped. Test both. Tier: **PU**.
- Prompt-line stripping: a line `"root@host:~# "` is removed, and a legitimate output line starting with `root@` but not ending in a prompt char is kept. Tier: **PU**.
- Data-loss candidate: `_SHELL_PROMPT_LINE_PATTERN` ends in `.*$` after the prompt, so output that begins on the same line as a prompt (for example `"root@host:~# foo"` where output lacks a leading newline) is deleted entirely. Test with that input and document the actual behavior. Tier: **PU**. This is a real risk, not just a style note.
- Blank-line collapse: `re.sub(r"\n{2,}", "\n", ...)` also collapses intentional blank lines in real command output (for example `cat` of a file with blank-line paragraphs). Test that a 2-line gap in output is preserved, or record it as an accepted loss. Tier: **PU**.
- Idempotence: applying the function to its own output yields the same string. Tier: **PU**. A cheap property check that catches double-strip regressions.

### Module import side effect
- `_SHELL_PROMPT_LINE_PATTERN` is built at import time from `KALI_USERS`. Test that every `KALI_USERS` member matches the prompt pattern. Tier: **PU**. A new user added to the enum without updating the pattern would otherwise leak prompt lines to the console.

---

## kali_registry.py

### `KaliBuildStatus` / `set_build_stage` / `clear_build_status` / `get_build_status`
- `set_build_stage` without `target_id` overwrites a previously set `target_id` with `None`. Test: set `(stage, "T")`, then set `(stage2)` with no target, and assert the target is now `None`. Whether this is a bug depends on whether callers rely on overwrite, which they currently do via `on_stage` passing `target_id=None` explicitly. Tier: **PU**.
- `clear_build_status` on a missing project is a no-op. Tier: **PU**.

### `KaliRegistry.get_manager`
- Single construction under concurrency: `asyncio.gather` of 10 `get_manager(project_id)` calls must construct and `start()` exactly once, and all must return the same instance. Why: this is the lock's core guarantee. Tier: **MD** (patch `KaliManger` with a fake whose `start` awaits an event).
- Global lock serializes all projects: `get_manager` holds `self._lock` across `manager.start()`, which is a long Docker build. A second project's `get_manager` (or `get_manager_if_exists` / `delete_manager`) blocks for the whole first build. Test: start project A with a blocking fake `start`, then assert `get_manager_if_exists(B)` returns within a short bound. This will currently fail, and it documents a real head-of-line blocking bug. Tier: **MD** (blocking fake is faithful for lock behavior).
- Failed `start()` caches nothing: after an exception from `start`, `has_manager` is False and a retry constructs a fresh manager. Tier: **MD**.
- Failed `db_manager.get_project_settings` (executor raises) caches nothing and propagates. Tier: **MD**.
- `settings is None` yields the default package set via `tool_groups.packages_for_enabled_tools(None)`. Test that it does not raise. Tier: **MD** (patch `db_manager`).
- Broadcast failure after caching: if `ws_registry.send_message` raises, the manager *is* cached but the caller gets an exception. Test that a retry returns the cached manager and does not re-start the container. Tier: **MD**.
- Container name: `momos-kali-worker-{project_id}`. Test that two projects produce distinct names and that the name is a valid Docker name for a UUID project_id. Tier: **PU**.

### `KaliRegistry.delete_manager` and name collision
- Pop-then-stop race: `delete_manager` pops under the lock and then awaits `manager.stop()` outside it. A `get_manager` for the same project during a slow `stop()` constructs a new `KaliManger` with the *same* container name `momos-kali-worker-{project_id}` while the old container is still stopping. Test: block `stop()` with an event, call `get_manager` concurrently, and assert the new manager does not start until the old stop completes (or the implementation serializes it). Why: this is a real Docker name conflict risk. Tier: **MD** for the ordering; confirming an actual Docker name conflict needs **RIO**.
- Missing project is a no-op with no stop call. Tier: **MD**.
- `stop()` raises: the manager is already removed from the dict, so the registry stays consistent, but the exception propagates. Test that `has_manager` is False afterwards. Tier: **MD**.

### `KaliRegistry.shutdown`
- Clears the dict under the lock and gathers `stop()` with `return_exceptions=True`. Test that one failing `stop()` does not prevent the others from running. Tier: **MD**.
- Exceptions are swallowed silently. Test that failures are at least logged. Currently not logged, so this test would fail and documents the gap. Tier: **MD**.
- `shutdown` during an in-flight `get_manager` waits for the lock, then stops the newly created manager. Test that a manager created during shutdown is also stopped (or not created after shutdown). Tier: **MD**.

### `has_manager` / `get_manager_if_exists`
- `has_manager` reads without the lock. This is safe on a single loop, so the test just documents that. Tier: **PU**.
- `get_manager_if_exists` must not construct a manager. Test with an unknown project: returns None and `KaliManger` is never called. Tier: **MD**. This is important because its docstring says cleanup paths must not spin up containers.

---

## Testability blockers

1. **Monotonic clock captured at class definition (kali_session.py).** `created_at` and `last_activity` use `field(default_factory=time.monotonic)`. The function reference is bound when the dataclass is defined, so patching `time.monotonic` or the module's `time` later does not affect new sessions. Idle-timeout and read-window tests cannot inject time without passing explicit timestamps or a clock object into `KaliSession`. Recommend a `clock: Callable[[], float] = time.monotonic` parameter or a module-level `_now()` indirection, and have tests substitute the latter.
2. **Real wall-clock waits hard-wired into console flow (kali_user.py).** `CONSOLE_SESSION_OPEN_READ_SECONDS = 3` is a module constant used inside `create_session`, so every test that exercises creation sleeps (or must patch the module attribute). Acceptable with patching, but there is no injected sleep or read-window parameter.
3. **Global mutable singletons with no reset (kali_registry.py, kali_user.py).** `kali_registry`, `kali_user_registry`, and `ws_registry` are module-level instances. Tests must reach into private state (`_active_managers`, `_build_status`, `active_users`, `pending_users`) to isolate, and `ws_registry.add_hook` hooks are never removed, so state leaks across tests. Recommend a `reset()` or constructor injection.
4. **Hardcoded construction in `KaliRegistry.get_manager`.** It calls `KaliManger(...)` directly and `db_manager.get_project_settings` and `tool_groups.packages_for_enabled_tools` by name. No factory parameter, so tests must patch `kali_registry.KaliManger` and `kali_registry.db_manager` at the *use* site. Patching at the source module will not work because of `from ... import` binding.
5. **Same binding issue for `ws_registry` and `kali_registry` in kali_user.py.** `from src.websocket import ws_registry` and `from .kali_registry import kali_registry` bind names at import. Tests must patch `kali_user.ws_registry` and `kali_user.kali_registry`, not the originals.
6. **Fire-and-forget task with no handle (kali_user.py `create_user`).** `asyncio.create_task` return value is discarded, and the method returns a string immediately. Deterministic tests cannot `await` completion; they must poll `pending_users` or patch `asyncio.create_task`. Recommend returning the task or accepting an injected task factory.
7. **Thread-hop in `on_stage` (kali_user.py `KaliUser.create`).** It calls `asyncio.get_running_loop()` and `run_coroutine_threadsafe`. Tests need a real running loop and a real worker thread to exercise it faithfully. A fake that runs synchronously hides the threading contract. Acceptable as **MD** with a real thread, but not as a pure unit test.
8. **Import-time side effects.** `kali_user.py` imports `kali_manager` (`KALI_USERS`, `_ANSI_ESCAPE_PATTERN`), `src.websocket`, and `src.core` at module load. Whether those modules touch Docker or the DB at import was not verified in this scope; if they do, every test importing these modules needs them stubbed first.
9. **Idle sweep and read window not testable from these files.** Their implementation is in `kali_manager.py`. Confirm there is an injectable clock and sweep interval before writing timing tests there; `SESSION_SWEEP_INTERVAL_SECONDS` is a constant, so a test that asserts the reap boundary must either patch it or accept up to one interval of slack.

No other eager real I/O at construction was found in these three files. `KaliRegistry.__init__` creates an `asyncio.Lock()` at construction, which is fine on Python 3.10+ but binds to the loop on older versions, so module-level singletons may need care if tests use per-test loops.
