# Crawler report: `backend/src/core/kali_integration/kali_manager.py`

File: `/home/mainskown/Pulpit/Coding/Momos/backend/src/core/kali_integration/kali_manager.py` (1661 lines, read in full).

Also grepped callers (read-only): `KaliManger(` is constructed in `src/core/kali_integration/kali_registry.py:53`; `session_closed_notifier` is wired in `src/core/kali_integration/kali_user.py:288`; `prepare_nftables` is called from `src/services/agent_service.py:596, :687` and `src/core/agent/agent_tools.py:1198`; `command_lock` is acquired by callers in `src/core/agent/agent_tools.py` (lines 1065, 1181, 1236), NOT by `execute()` itself.

Test tiers used below:
- PU = pure unit (no Docker, no sockets)
- MD = mocked dependency (fake `docker` client, or a fake exec/`_exec_in_container`)
- LS = local socket only (socketpair or loopback TCP, no Docker)
- RD = real Docker, but a minimal container suffices (not the production Kali image)

---

## Module-level helpers: `_looks_like_shell_prompt`, `_looks_ready`, `_leading_token`, `_check_confusion`
- PU: prompts with ANSI noise around them, e.g. `"\x1b[?2004h momos@bd30a780249c:~$ "` -> True; ftp `"ftp> "` -> False with no extra pattern, True with `_FTP_PROMPT_PATTERN`. Why: these decide early exit from reads; a miss means every command pays the full wait window, a false match truncates output.
- PU: false-positive shapes in target output, e.g. a log line ending in `root@target:/var$`. Why: this matches `_SHELL_PROMPT_PATTERN` and can cut a still-running command's read short. Assert the current behavior explicitly, since it is a known weakness.
- PU: OSC escape sequences (`\x1b]0;title\x07`) are NOT stripped by `_ANSI_ESCAPE_PATTERN`. Test that a prompt followed by an OSC sequence is or is not detected, and pin whichever is intended.
- PU: `_check_confusion` with a dynamic pattern (msfconsole `[-] Unknown command: foo`) counts only when the captured token equals the sent token; a mismatch must return False. Also `python3` with `SyntaxError` (group-less pattern) returns True for ANY sent token. Why: a long-running python session whose target-supplied output contains "SyntaxError" twice would be promoted away from by `promote_stuck_session`. Test this as a false-positive guard.
- PU: `_leading_token("/usr/bin/MSFCONSOLE -q")` -> `"msfconsole"`; empty string -> `""`.

## `_TELNETLIB_SHIM_SOURCE` (module string) and `TELNETLIB_SHIM_PATH`
- PU: `base64.b64decode(base64.b64encode(src))` round-trips and `ast.parse(src)` succeeds. Why: the shim is shipped via `echo <b64> | base64 -d > path` inside a root `bash -c`; a corrupt or non-compiling payload would silently break `searchsploit_run` for vsftpd-style exploits.
- LS: exec the source into a namespace and run `Telnet.connect/write/read_until/read_some/read_all/close` against a loopback TCP server. Test: `read_until` returns data up to and including the match and leaves the remainder buffered for the next `read_some`; `read_until(timeout=0)` returns promptly; `read_until` on peer EOF returns partial data; `write` before `open` raises OSError. Do not use a real container for this.
- Note: `_is_configured_correctly` only checks `python3 -c 'import telnetlib'`. On Python >= 3.13 that passes only if the shim is present, but it does not verify its content. Test with a mocked exec that the shim-write command targets exactly `TELNETLIB_SHIM_PATH`.

## `KaliManger.__init__`
- MD: patch `docker.from_env` to raise `DockerException` -> expect `RuntimeError("Docker daemon is not available")`. Why: this is the only constructor error path; a regression that leaks a raw DockerException breaks the callers in kali_registry.py.
- MD: `packages=None` -> `self.packages == DEFAULT_KALI_PACKAGES`; `packages=[]` -> `()`. Why: `_is_configured_correctly` runs `dpkg -s` with the joined list, so an empty list produces `dpkg -s` with no arguments, which fails and makes every reuse rebuild the container forever. Test that this is either rejected or handled.
- PU: `DEFAULT_KALI_PACKAGES` contains `sshpass`, `bsdextrautils`, `dirb`, `libcap2-bin`, and no uncommented `metasploit-framework`. Only useful as a regression guard for the agent_tools dependencies it documents.
- PU/MD: `packages` is joined unquoted into root `bash -c` commands (`apt-get install ... {packages}`, `dpkg -s ...`). If packages can ever come from config or user input, test a name with `;` or spaces and expect `shlex.quote` behavior. If the input is always trusted, record this as a documented assumption.
- MD: asyncio.Lock creation is safe outside a loop on modern Python; a test that constructs the manager in a sync fixture and then uses it in an async test verifies this.

## `KaliManger.start` / `_report` / `_create_container` (container lifecycle, the core)
Trace of `_create_container`, read carefully:
- `containers.get` NotFound -> create path. Any OTHER docker exception from `get` propagates uncaught.
- Existing and not running -> `start()`+`reload()`. If that raises, the code sets `existing_container = None` and then falls through to `existing_container.remove(force=True)` on line 535, which is an `AttributeError` on None. The stated "could not restart, rebuild" path crashes instead and never removes the stale container.

Tests:
- MD (HIGH PRIORITY, likely real bug): fake container with `status="exited"` whose `start()` raises `docker.errors.APIException`. Expected: a clean rebuild path (remove stale, run new). Actual: AttributeError. Assert on what happened (`containers.run` called, stale `remove` called), which catches the regression whichever way it is fixed.
- MD: existing `status="running"` and `_is_configured_correctly` True -> `containers.run` NOT called, `self.container` is the existing one, no `remove`. Why: verifies the reuse fast path; a regression here re-downloads apt packages on every backend restart.
- MD: existing running but misconfigured -> `remove(force=True)` called exactly once, then `containers.run` with the same name. Why: the rebuild path must not reuse the broken container.
- MD: existing `status="created"` (not running, start succeeds, `reload()` leaves it "created"/"exited"). Expected: remove then rebuild, not reuse.
- MD: `containers.run` kwargs assertion: `image == "kalilinux/kali-rolling:latest"`, `cap_add == ["NET_ADMIN","NET_RAW"]`, `remove=True`, `tty=True`, `detach=True`, `ports` == `{"4444/tcp":4444,...,"4448/tcp":4448}`. Why: these are the production contract; a silent change (e.g. dropping NET_RAW) breaks nmap/nftables. Note this is a contract pin, not a tautology, because the code under test builds the kwargs.
- MD: `_configure_container` raises mid-way (e.g. fake exec returns exit 100 on `apt-get install`). Expected today: `start()` raises RuntimeError, `self.container` is left pointing at the half-configured container, and the container is NOT removed. Test pins this and flags it: the next `start()` should detect the broken state and rebuild, which the reuse check handles via `_is_configured_correctly`, but nothing else cleans up. Also assert `_configure_container` stops at the first failure (later steps not executed).
- MD: post-setup `_is_configured_correctly()` returns False after a fresh build -> RuntimeError "failed post-setup verification".
- MD: concurrent `start()` calls for the same name: both see NotFound, second `containers.run` raises name-conflict APIException. Test that the failure is surfaced and the first container is still usable. Consider a `start()` lock; there is none.
- MD: `on_stage` callback order: checking_container -> starting_container -> updating_packages -> installing_packages -> creating_user -> verifying_setup. Note `_report` is invoked from the executor thread, not the loop thread. Test that a callback receives calls in order, and document the threading.
- RD (optional): a real Docker lifecycle test with a tiny image (`alpine`/`busybox`) and `_configure_container` stubbed, to exercise real `containers.get/run/remove` semantics and name conflicts. Needs the module constants overridden; see Testability blockers.

## `_is_configured_correctly`
- MD: each of the 6 checks is actually called with the right command: `dpkg -s <packages>`, `id -u momos`, `nft list ruleset`, `getcap /usr/bin/nmap | grep -q cap_net_raw`, `python3 -c 'import telnetlib'`, `test -f <rockyou.txt>`. Test by making exec fail on exactly one command at a time and asserting the result is False. Why: it's the only reuse gate; a missing check lets a broken container be reused.
- MD: a RuntimeError on any single check -> False (the function swallows it and prints).
- MD (likely real gap): `exec_run` raises `docker.errors.APIException` (e.g. container was removed/stopped externally, "container is not running") -> the function does NOT catch it (only `RuntimeError` is caught), so the exception escapes `_create_container`. Test and decide whether that should be False.
- MD: the check does NOT verify host port bindings (4444-4448), the `cap_add` set, or the image. A stale container created by older code with different ports or caps is reused silently. Test with a fake container whose `attrs["HostConfig"]["PortBindings"]` lacks the reverse-shell ports; the current behavior is "reused" (pin it, and flag it).
- PU/MD: `_is_configured_correctly` with `self.packages=()` -> expect False (see `__init__` above).

## `_exec_in_container`
- MD: `timeout_seconds=None` -> command is passed unchanged to `exec_run(cmd=["/bin/bash","-c",cmd], user=..., workdir=...)`. `user="momos"` -> workdir `/home/momos`; `root` -> `/`.
- MD: `timeout_seconds=N` -> command prefixed with `timeout --kill-after=5 N `. Exit 124 or 137 -> RuntimeError containing "timed out". Exit 0 -> returns decoded output. Other nonzero -> RuntimeError "failed with exit code".
- MD (real semantic gap): `timeout` only wraps the FIRST simple command. `execute("a && b", timeout_seconds=120)` yields `timeout 120 a && b`, so `b` runs unbounded. Test this and decide whether execute() should wrap the whole command (e.g. `timeout ... bash -c '<cmd>'`) or callers must avoid compound commands. `execute()` is the path used by agent tools, so this matters.
- MD: exit 124/137 from a command that ran WITHOUT `timeout_seconds` is returned as a normal failure (correct). With a timeout, a command that itself exits 124 (or was OOM-killed -> 137) is misreported as "timed out". Minor, but pin it.
- MD: `result.output` as bytes is decoded with `errors="replace"`; as a non-bytes value it is `str()`-ed. Test both.
- MD: `self.container is None` -> RuntimeError "Container is not running" before any exec.
- MD: `apt-get update` and `apt-get install` in `_configure_container` run WITHOUT a timeout (default `timeout_seconds=None`). A hung mirror can block the executor thread forever. Test or flag.

## `_session_key`, `_owner_key`, `_session_number_key`, `next_session_number`
- PU: key formats are stable (`"t::r::n"`, `"t::r"`, `"t::user"`). Why: `close_sessions_for_target` filters by the `f"{target_id}::"` prefix, so these shapes are load-bearing.
- PU/async: `next_session_number` is monotonic per (target, user), independent across users (root and momos count separately), and never repeats after `_session_numbers` is consulted. Run 50 concurrent calls via `asyncio.gather` and assert the set of results is exactly 1..50.
- PU: the counter is NOT reset by closing sessions (intended). Test that closing "root-1" and asking again yields 2.

## `_get_session`, `_get_current_session`, `has_current_session`, `get_current_session_name`, `get_current_session`
- PU (fabricated KaliSession stub, no socket needed): unknown name -> KaliSessionError with "No such session"; closed session -> KaliSessionError containing `close_reason`; no current pointer -> KaliSessionError "No current session"; `get_current_session` returns None (never raises) in all three cases.
- Note: these methods are per-owner. Test that owner A cannot see owner B's current pointer on the same target.

## `_open_session_sync`
- MD: `client.api.exec_create` is called with `stdin/tty/stdout/stderr=True`, `user=str(user)`, `workdir` `/home/momos` for momos and `/` for root; `exec_start(exec_id, socket=True, tty=True)` is called and the returned object's `._sock` is what's returned. Why: the docstring pins that `._sock` is a docker-py internal; the test should fail loudly if the fake shape changes.
- MD: `self.container is None` -> RuntimeError before any API call.
- Note: `exec_create` on a removed container raises a raw docker exception that `open_session` propagates unwrapped (not KaliSessionError). Test and decide.

## `_session_io_sync` (the hardest unit; it takes a raw socket, so it is testable without Docker)
Its parameters `wait_seconds`, `extra_ready_pattern`, and `prompt_reappear_grace_seconds` are injectable, so tests can use small values.
- LS: peer writes `"out\n"` then goes quiet; with `wait_seconds=0.6` the call returns `"out\n"` after about 0.6 s. Asserts the idle-window ceiling.
- LS: peer writes output then `"momos@h:~$ "` and goes quiet; with `prompt_reappear_grace_seconds=0.05` and `wait_seconds=5`, the call returns in well under 5 s. Why: the early-exit is the whole performance point (the docstring says ~95% of nmap wall time was idle wait).
- LS (regression for the documented production bug): with `data=b"nmap ...\n"`, the peer ECHOES the input line ending with the prompt before real output; the call must NOT return at the echo. Assert the result includes the post-echo output. This is the fix the comment describes; a test that pins it prevents reintroduction.
- LS: peer closes (recv returns b"") -> `EOFError("session process exited")` escapes the executor function.
- LS: `data=None` bare poll with prompt already present -> early exit from the first chunk (prompt_check_armed path).
- LS: sendall timeout (peer never reads, send buffer full, `SOCKET_WRITE_TIMEOUT_SECONDS` small) -> socket.timeout raised from the send, which is NOT inside the try block, so it escapes as OSError. `_session_io` then closes the session. Test that behavior.
- LS: a socket.timeout in the recv loop is swallowed and the function returns what it has (the intended "no more output" path).

## `_session_io` (async; the EOF/OSError closure paths and the state machine)
- MD (with a stub `_session_io_sync` or socketpair): EOFError path -> session removed from registry, `session.closed=True`, `close_reason` contains the exit code from `client.api.exec_inspect`, and `KaliSessionError` is raised with "process exited (exit code N)". Verify `exec_inspect` is called with the exec_id.
- LS: OSError path (peer RST, or `sock.close()` from another thread mid-recv) -> KaliSessionError "hit a socket error"; the session is removed and closed. No deadlock: the test must not hold io_lock while calling `_close_session`. Use `asyncio.wait_for` with a short timeout to catch a regression to deadlock.
- PU/async: wait clamp: `wait_seconds=0` -> 0.5; `wait_seconds=10**6` -> `MAX_READ_WINDOW_SECONDS`.
- PU/async: empty output -> returns `NO_OUTPUT_MESSAGE`, and `last_activity` is still updated.
- Confusion/state-machine tests (no socket needed if you call the state logic via a stubbed `_session_io_sync` returning canned text):
  - Shell prompt output -> `at_shell_prompt=True`, `confusion_streak=0`, `active_program=None`.
  - Transition from shell prompt to non-prompt with `sent_text="ftp host"` and `had_prior_io=True` -> `active_program == "ftp"`.
  - Transition on the very first call (`had_prior_io=False`) -> `active_program` is NOT clobbered (the launch command's tag is kept).
  - Inside a curated program (`ftp`), two consecutive turns producing `?Invalid command` for sent `"foo"` -> `confusion_streak == 2`. A turn with a 530 login error must NOT increment the streak (the code comment says so explicitly). Test this regression.
  - Uncurated program (`nc`) producing any error text -> streak unchanged.
  - Bare poll (`data=None`) while stuck -> streak unchanged.

## `run_in_current_session` / `run_in_session` / `interrupt_session` / `_write_to_session_sync`
- MD (fake `_session_io` or fake session): `input="ls"` -> data `b"ls\n"`; `input=None` -> data None (bare poll).
- MD: `run_in_session` uses `_CONSOLE_PROMPT_REAPPEAR_GRACE_SECONDS` (0.3), while `run_in_current_session` uses the 2.0 default. Why: the two callers have different UX contracts.
- MD: `interrupt_session` when `session.io_lock` is NOT locked -> `_session_io` is called with `b"\x03"`. When the lock IS held -> `_write_to_session_sync` is called with `b"\x03"` directly, and the returned message is the "Sent Ctrl-C while a previous read..." text. Test that the locked branch does not await the lock (use a held asyncio.Lock and `wait_for` with a short timeout).
- LS: while a blocking read is in flight on one thread, a `sendall(b"\x03")` from another thread succeeds and unblocks the read (or the read returns the interrupt's output). This is the documented reason the lock-busy branch exists; it is worth a real-socket test because it relies on concurrent send/recv on one socket.
- Note: `_write_to_session_sync` calls `sock.settimeout()` concurrently with a `recv` blocked on the same socket in another thread. Python applies the new timeout only to subsequent calls, so the in-flight recv keeps its old timeout. Confirm this is intended.

## `promote_stuck_session`
- PU/async (stub sessions): `confusion_streak < 2` -> returns None and changes nothing. Streak >= 2 on a session with a distinct name (e.g. "ftptest") -> that session is left in `sessions` under its name, the current pointer moves to "default", and the return value is "ftptest".
- PU/async: stuck session IS "default" -> renamed to `recovered-1` (and `recovered-2` if that exists), re-keyed in `sessions`, a new default is opened via `open_session` (MD: stub `open_session` or the `_open_session_sync` path), and the return value is `recovered-1`. Assert the old key is gone.
- PU/async: an existing non-closed "default" session is reused: `open_session` is NOT called, and the pointer moves to it.
- Bug to pin: `session.confusion_streak = 0` is set before `open_session` runs. If `open_session` then raises (e.g. `MAX_SESSIONS_PER_TARGET` reached, or the default name is pending), the streak is already cleared and the exception escapes. Test whether a second call promotes again (it will not). Decide the intended behavior.
- PU/async: concurrency. Two concurrent `promote_stuck_session` calls on the same owner with a stuck session. Under the lock only one should rename; the other should see streak 0 and return None. Test with `asyncio.gather`.

## `switch_session`, `_reassign_current_after_close`, `close_session`
- PU/async: `switch_session` to an unknown name raises and leaves the current pointer untouched.
- PU/async: `_reassign_current_after_close` falls back to another open session of the SAME `agent_run_id` only; it must not pick a sibling owner's session on the same target. Test with two owners.
- PU/async: when the closed session was not the current pointer, `_reassign_current_after_close` is a no-op.
- PU/async: `close_session` returns False for an unknown name and True for a known one; after a True, the pointer falls back or is cleared.

## `_remove_from_registry`, `_close_session_locked`, `_force_close_socket_sync`, `_close_session`
- PU/async (real socketpair, no Docker): `_close_session(force=False)` while io_lock is held waits for the lock; `force=True` closes the socket immediately even while the lock is held. Test with a held lock and `wait_for`.
- PU/async: double close is a no-op (`session.closed` already True). Assert `sock.close` is called once.
- Likely real bug (race): `_remove_from_registry` pops by KEY with no identity check. Sequence: session A ("x") is force-closed, which removes it from `sessions`; a new session B ("x") opens with the same key; A's blocked `_session_io` then gets OSError and calls `_remove_from_registry(A)`, which pops the key and DELETES B from the registry while B's socket is still open (orphaned session). Test: after the A-cleanup runs, `sessions[key]` must still be B. Fix would be `if self.sessions.get(key) is session`.

## `close_sessions_for_target`, `close_sessions_for_run`, `close_all_sessions`
- PU/async (stub sessions): `close_sessions_for_target` closes every session for the target across owners and clears the pointers whose key starts with `f"{target_id}::"`; a target with a prefix collision (`"t"` vs `"t2"`) must not be affected.
- PU/async: `close_sessions_for_run` closes only the given owner's sessions, and only pops that owner's pointer. A sibling run's sessions and pointer must survive.
- PU/async: `close_all_sessions` clears `current_session` entirely.
- Race: sessions opened concurrently during `close_all_sessions` (between its two lock sections) can survive and remain open after `stop()`. Test with a gate in `_open_session_sync` and inspect `sessions` afterwards.

## `open_session` (capacity, duplicates, reservations)
- PU/async with a stub `_open_session_sync` (patch `loop.run_in_executor` or the method):
  - Duplicate name for the same owner (open, not closed) -> KaliSessionError "already open".
  - Same name for a DIFFERENT agent_run_id on the same target -> succeeds (namespacing).
  - Same name while the first open is still in `_pending_sessions` (gate the stub) -> KaliSessionError. This is the TOCTOU fix; test with two concurrent `gather`ed calls and exactly one success.
  - Capacity: `MAX_SESSIONS_PER_TARGET` open across ALL owners of the target -> KaliSessionError "Too many open sessions". Pending reservations count toward it too.
  - Failure of `_open_session_sync` -> `_pending_sessions` entry is discarded (assert via a later successful open of the same name), and the original exception propagates.
  - Successful open sets `sessions[key]`, sets `current_session` for that owner, and tags `active_program=_leading_token(command)` (e.g. `"msfconsole -q"` -> `"msfconsole"`).
  - Reopening a name whose existing entry is closed is allowed.
- Note the sweep is started by `_ensure_session_sweep_running` on success only.

## `_sweep_idle_sessions` / `_ensure_session_sweep_running`
- Timing: the sweep sleeps `SESSION_SWEEP_INTERVAL_SECONDS` (imported constant) and compares `time.monotonic()` against `SESSION_IDLE_TIMEOUT_SECONDS`. Both are read as module globals, so tests can monkeypatch `kali_manager.SESSION_*` to tiny values, but `time.monotonic` is used directly (not injectable).
- PU/async with patched constants: an idle session (io_lock free, `last_activity` old) is closed with reason "idle timeout" and the pointer is reassigned; a session whose io_lock is held is NOT closed even if old; a fresh session is NOT closed.
- MD/async: `session_closed_notifier` is awaited with `(target_id, name)` for each idle-closed session and NOT for explicit `close_session`.
- Likely real bug: any exception raised inside the sweep loop (e.g. `session_closed_notifier` raising, or `_close_session` raising) is NOT caught; only `CancelledError` is. The task dies silently, and idle sessions are never reaped again until another `open_session` restarts the sweep. Test: notifier raises -> does the sweep task survive, or is it done? Expected: survive.
- PU/async: the sweep returns (task ends) when `sessions` is empty; a subsequent `open_session` restarts it (`_session_sweep_task.done()` is True then new task created).
- PU/async: `stop()` cancels the sweep task and sets it to None.

## `prepare_nftables` (firewall scoping; the most security-relevant unit)
Because `execute()` is patched or stubbed, these can be tested as MD: record the command list and assert on its order and content.
- MD: sequence begins with `destroy` for both tables, then `add table`, then the OUTPUT chain (`policy accept`), then the `ftp-helper` ct object, then the established/related accept, then per-target rules, then the DNS accepts, and the FINAL rule per family is `meta skuid momos drop`. Assert the drop is last per family. Why: a missing or misordered drop silently opens egress.
- MD (real security gap, fail-open): the OUTPUT chain's default policy is `accept`, and the scoping is a series of separate `execute()` calls with no transaction. If any call after the chain creation fails (for example the final drop rule, or the ct helper), `execute` raises, the function aborts, and momos traffic is UNRESTRICTED. Test: make the Nth `execute` raise and assert what the function does. It currently does not roll back or fail closed. Also test that the failure propagates to the caller rather than being swallowed.
- MD: `target.ipv4 is None` -> no `ip daddr` rules for IPv4, only DNS and drop. `target.ipv6 is None` -> same for IPv6.
- MD: `target.ports=[80,443]` -> protocol match `tcp dport { 80, 443 }` and `udp dport { 80, 443 }`. `target.ports=None` or `[]` -> `meta l4proto 6` and `meta l4proto 17`.
- MD: ICMP accept for IPv4 uses `meta l4proto 1`; ICMPv6 for IPv6 uses `meta l4proto 58`.
- MD: FTP helper rule `tcp dport 21 ct helper set "ftp-helper"` is emitted for the target's address in both families, and it is emitted BEFORE the target's allow rules.
- MD: DNS (udp and tcp port 53) accepts to any resolver are emitted, for both families.
- Concurrency (serious, product-level): ONE table pair (`MOMOS_IPv4`/`MOMOS_IPv6`) is shared by the whole container, and `prepare_nftables` destroys and rebuilds it. `agent_service.py` shares one manager per project while several targets can run. Two overlapping calls for different targets interleave: target A's rules are replaced by target B's. Test: two concurrent `prepare_nftables` calls with a fake `execute` that yields between steps; assert the final ruleset only permits one of the targets. Because `execute()` does not take `command_lock`, nothing serializes this in this file; check whether callers hold `command_lock` (agent_tools.py:1198 is inside a path that does; agent_service.py:596/687 need checking).
- RD (real kernel): run the generated rules in a container with NET_ADMIN and nftables, then `nft list ruleset` and assert the expected table/chain/rule text. Also verify `ct helper` creation: it needs the host kernel's `nf_conntrack_ftp` module, which can be missing or unloadable. A test that creates the ct helper should be skipped (not failed) when the module is absent.

## `execute`
- MD: `execute` runs `_exec_in_container` in the default executor with `(command, user, timeout_seconds)` in that order; default user is momos and default timeout is `DEFAULT_COMMAND_TIMEOUT_SECONDS` (120).
- Note: `execute` does not acquire `command_lock`. Serialization is the caller's job (agent_tools.py takes it). Test the default-executor starvation risk: each open session parks one executor thread for up to `MAX_READ_WINDOW_SECONDS`, and `run_in_executor(None, ...)` uses a pool of about `min(32, cpu+4)` workers. With enough sessions, `execute()` calls queue behind blocked reads. Test with a small fake pool or `loop.set_default_executor`.

## `stop` and `__del__`
- MD/async: `stop()` cancels and nulls the sweep task, closes all sessions, calls `container.stop()` once, and sets `container=None`. A second `stop()` is a no-op.
- MD/async (likely gap): `container.stop()` raises (container already removed externally, `remove=True` means it vanishes on stop). Currently the exception propagates and `self.container` stays set, so a retry will fail the same way. Test and decide.
- MD: `__del__` calls `container.stop()` and swallows exceptions. It performs blocking Docker I/O during garbage collection, possibly on a non-loop thread, and does NOT close sessions. Test that `__del__` with `container=None` does nothing. Flag that GC of one manager stops the shared container even if another manager (or a reused container reference) still uses it.

---

## Testability blockers

1. Eager Docker I/O in the constructor. `KaliManger.__init__` calls `docker.from_env()` unconditionally. With docker-py's default `version="auto"`, this negotiates the API version with the daemon (verify against the pinned docker-py in uv.lock), so merely constructing the object needs a live daemon or a patch. There is no `client` injection parameter. Workaround for tests: `monkeypatch` `kali_manager.docker.from_env`, or assign `manager.client` after patching.
2. Hardcoded image and runtime config, inline and not overridable: the image `kalilinux/kali-rolling:latest` is a literal in `_create_container`, and `cap_add`, `tty`, `remove`, and the port map (`REVERSE_SHELL_PORT_RANGE` 4444-4448, published on all host interfaces) are also inline or module constants. There are no image, resource (`mem_limit`, `nano_cpus`, `pids_limit`), or network overrides. A minimal test container cannot be used through the public API without patching `containers.run`.
3. Debian/Kali-specific paths and commands are hardcoded: `/usr/bin/nmap`, `/usr/share/wordlists/rockyou.txt(.gz)`, `/usr/lib/python3/dist-packages/telnetlib.py`, `/home/momos`, `apt-get`, `dpkg`, `setcap`, `nft`. Any non-Kali real-container test needs these constants monkeypatched, and `_configure_container` cannot run against a minimal image (it needs apt and about 25 packages). The practical approach is to skip `_configure_container` in RD tests and drive `_exec_in_container`/`prepare_nftables` directly.
4. Reuse check is incomplete: `_is_configured_correctly` does not verify image, port bindings, or capabilities, so tests about reuse must mock `attrs` carefully, and production behavior is "reuse any container that passes six execs."
5. No clock or randomness injection for idle timeouts. The sweep reads `SESSION_SWEEP_INTERVAL_SECONDS` and `SESSION_IDLE_TIMEOUT_SECONDS` as module globals (monkeypatchable), and `last_activity` and the sweep use `time.monotonic()` directly, which is not injectable. Real-time sleeps make sweep tests slow unless the constants are patched to tiny values.
6. Session I/O has good seams: `_session_io_sync` takes a raw socket plus `wait_seconds`, `extra_ready_pattern`, and `prompt_reappear_grace_seconds`, so it is testable with `socket.socketpair()` without Docker. `_open_session_sync` depends on `client.api.exec_create`/`exec_start` and the private `._sock` attribute of docker-py's SocketIO wrapper, so fakes must mirror that shape.
7. `_report` and the `on_stage` callback run in an executor thread, which constrains any test or caller that expects loop-thread callbacks.
8. Module-level `_TELNETLIB_SHIM_SOURCE` and the constant tuples are importable and testable without any Docker dependency. Good seams.
9. No injection point for `command_lock` or `sessions_lock`; tests need the real asyncio locks, which is fine but means concurrency tests must use `asyncio.gather` with explicit gates.
10. Import-time side effects: none (module constants and regex compilation only). `asyncio.Lock()` objects are created in `__init__`, which is safe on current Python but means the manager must be built inside a running loop or a loop-agnostic fixture.
11. Global shared table: nftables table names `MOMOS_IPv4`/`MOMOS_IPv6` and the host port range are global per container, so any RD test that runs two containers on one host with the same names or ports will collide.
