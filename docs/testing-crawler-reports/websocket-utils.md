# Crawler report: `backend/src/websocket/*.py`, `backend/src/utils/*.py`

## Scope read

Read in full: `backend/src/websocket/websocket_messages.py` (221 lines), `backend/src/websocket/websocket_registry.py` (116 lines), `backend/src/websocket/__init__.py` (2 lines: star-import of messages, plus `ws_registry`), `backend/src/utils/exceptions.py` (37 lines), `backend/src/utils/__init__.py` (empty). Also checked call sites in `src/routers/websocket_router.py`, `src/core/agent/run_registry.py`, `src/services/agent_service.py`, `src/core/kali_integration/kali_user.py` and `src/core/kali_integration/kali_registry.py` to confirm how the registry is used. Nothing was modified.

Key finding: `WebSocketRegistry.connect()` dispatches hooks with a bare `asyncio.create_task(handler(message))`, so handler exceptions never reach the `except Exception` branch. That branch only catches synchronous failures in dispatch.

---

## websocket_registry.py

### `WebSocketRegistry.connect(websocket)`
- WHAT: A malformed or non-JSON text frame (e.g. `"not json"`, `""`, `'{"type":"Nope"}'`) is logged and the loop keeps reading, so the socket stays connected and the next valid frame is still dispatched.
  WHY: Guards the reader loop against a single bad client frame tearing down the session.
  TIER: mocked dependency (fake WebSocket whose `iter_text()` yields a scripted list of strings).
- WHAT: A valid message whose `type` has registered hooks invokes every hook exactly once with the validated model instance; a type with no hooks invokes nothing.
  WHY: Covers the `self.hooks.get(message.type, [])` lookup. The lookup works only because `WsTypes` members have name == value; a future mismatch would silently drop dispatch.
  TIER: mocked dependency (fake socket plus an `AsyncMock` hook).
- WHAT: A hook that raises must not stop the receive loop from processing subsequent frames. Also assert the error is actually observable (log output or task exception retrieved). Today the failure surfaces only as "Task exception was never retrieved" at GC time.
  WHY: Exposes that the "Error executing hook" branch is effectively dead for async handlers, so hook failures are silent.
  TIER: mocked dependency. Needs `await asyncio.sleep(0)` after the loop so the task runs.
- WHAT: The socket is removed from `active_sockets` exactly once after the iterator ends normally (client closed), and it is removed when `iter_text()` raises a non-WebSocketDisconnect exception (the `finally` still runs, and the exception propagates to the caller).
  WHY: Verifies the no-leak-on-abrupt-disconnect property. Note `iter_text()` in starlette 1.6.0 swallows `WebSocketDisconnect` itself, so the `finally` path is the only cleanup for other exception types.
  TIER: mocked dependency.
- WHAT: `accept()` is called before the socket is appended to `active_sockets`. If `accept()` raises, the socket is never registered and the exception propagates.
  WHY: Prevents broadcasting to a socket that never completed the handshake.
  TIER: mocked dependency.
- WHAT: Two sockets connected concurrently: a disconnect of one does not remove the other.
  WHY: Ensures `remove` targets the right element and the list is not corrupted.
  TIER: mocked dependency.

### `WebSocketRegistry.disconnect(websocket)`
- WHAT: Calling `disconnect` twice, or on a socket never registered, is a no-op and does not raise.
  WHY: `disconnect` runs from three places (the `finally` in `connect`, the send-failure path in `send_message`, and any external caller). Idempotency is the reason the guard exists.
  TIER: pure unit (plain object is enough for identity checks).
- WHAT: A socket removed by a failed send and then again by the `finally` of `connect` leaves `active_sockets` unchanged the second time.
  WHY: The most likely real race: send failure and client disconnect both fire for the same socket.
  TIER: mocked dependency.

### `WebSocketRegistry.send_message(message)`
- WHAT: Fan-out isolation. With sockets A, B, C where B's `send_text` raises, A and C still receive the identical JSON string, B is removed from `active_sockets`, and the call returns normally without raising.
  WHY: Core fan-out guarantee. Each per-client coroutine swallows its own exception, so one dead client must not block or fail the broadcast to others.
  TIER: mocked dependency (fake sockets with `send_text` as `AsyncMock`, one with `side_effect=RuntimeError`).
- WHAT: Every socket receives byte-identical payloads: the message is serialized once with `model_dump_json()` and that same string is sent to each client.
  WHY: Catches a regression where per-socket serialization or mutation would produce different payloads.
  TIER: mocked dependency.
- WHAT: Empty registry (`active_sockets == []`) returns without calling `asyncio.gather` and without error.
  WHY: Broadcasts from agents run even when no dashboard is connected. The `if tasks:` guard is the path under test.
  TIER: pure unit (async, no fakes needed).
- WHAT: The socket list is snapshotted (`list(self.active_sockets)`) before fan-out, so a socket that disconnects mid-broadcast does not cause skipped or erroring iteration.
  WHY: Guards against "list changed size during iteration" bugs when `disconnect` runs inside the gather.
  TIER: mocked dependency (a fake `send_text` that calls `registry.disconnect` on another socket mid-send).
- WHAT: A message that cannot be serialized (e.g. a `dict` or field containing a non-JSON value) raises before any socket is written to, and no socket is removed.
  WHY: `model_dump_json()` runs outside the per-socket try block. Confirms failure is loud and does not drop clients.
  TIER: pure unit for the serialization step; mocked for the socket side.
- WHAT: `send_text` is invoked with a single `str`, not bytes.
  WHY: Starlette `send_text` contract. Cheap regression check on the send call shape.
  TIER: mocked dependency.
- Design note (not a failing test): concurrent `send_message` calls from different tasks may call `send_text` concurrently on the same socket. Worth a stress test with a fake socket that asserts no overlapping `send_text` invocations, but only if the ASGI server is not guaranteed to serialize writes. Low priority.

### `WebSocketRegistry.add_hook(message_type, callback)`
- WHAT: Registering the same bound method or function twice results in one invocation per message. Registering two distinct callbacks results in both being called.
  WHY: Dedup is identity-based (`callback in list`). It prevents double handling after re-registration, which matters because `agent_service.py:117` and `kali_user.py:275-281` call `add_hook` at import or setup time.
  TIER: pure unit for list state; mocked dependency for the invocation count.
- WHAT: A lambda registered twice is NOT deduplicated (two list entries).
  WHY: Documents the real limitation of identity-based dedup so nobody relies on it for lambdas or `functools.partial`.
  TIER: pure unit.

### Module-level `ws_registry` singleton
- WHAT: Tests should construct `WebSocketRegistry()` directly rather than touching `ws_registry`.
  WHY: The singleton accumulates hooks registered at import time by `agent_service.py` and `kali_user.py`. Using it in tests causes cross-test leakage.
  TIER: n/a (guidance for test setup).

---

## websocket_messages.py

### `WebSocketMessage.__init_subclass__` (type-override guard)
- WHAT: Defining a subclass with no own `type` annotation raises `TypeError`.
- WHAT: Defining a subclass annotated with `Literal[WsTypes.WebSocketMessage]` raises `TypeError`.
- WHAT: A correctly declared subclass (e.g. `Literal[WsTypes.AgentMessage]`) is accepted and does NOT raise. This guards against the substring check being too broad.
  WHY: Without these, a new message class could silently inherit the base `type` and be unroutable. The guard is implemented by substring-matching `str(annotation)`, so tests should cover both the failing and passing forms.
  TIER: pure unit. Define the classes inside the test (see blocker on global registration).

### `InboundMessage` / `OutboundMessage` registration side effects
- WHAT: Every concrete subclass is appended to exactly one of `REGISTERED_INBOUND_MESSAGES` or `REGISTERED_OUTBOUND_MESSAGES`. Assert the set of registered classes matches the expected inbound and outbound lists, so a forgotten base class or a misfiled class fails the test.
  WHY: The discriminated unions (`InboundTrafficUnion`, `OutboundTrafficUnion`) are built from these lists. A missing registration means the registry cannot validate that message type.
  TIER: pure unit.
- WHAT: Each concrete class in the module can round-trip through `TypeAdapter(InboundTrafficUnion)` (inbound) or `TypeAdapter(OutboundTrafficUnion)` (outbound) using its own `model_dump_json()` output.
  WHY: Catches a field that serializes but cannot be re-validated (e.g. a field typed as an unsupported union or a missing default).
  TIER: pure unit.
- WHAT (latent bug): `InboundTrafficUnion` and `OutboundTrafficUnion` are built once at import time. Any subclass defined in another module after this file loads is in the registry list but not in the union, so `ws_registry`'s adapter silently rejects it. No such external subclass exists today (grep confirmed all subclasses are in this file), so the test should pin that invariant: "every registered class appears in the union".
  WHY: Prevents a silent validation failure if someone adds a message class elsewhere.
  TIER: pure unit.

### Inbound message validation (`SendCommandMessage`, `CreateConsoleSessionMessage`, `CloseConsoleSessionMessage`, `AgentInterruptResponseMessage`)
- WHAT: `CreateConsoleSessionMessage.user` accepts only `"root"` and `"momos"`. Test `"admin"`, `""`, `"Root"` (case), and `None` are rejected.
  WHY: This is a security-relevant allowlist controlling which Kali user a console opens as.
  TIER: pure unit.
- WHAT: `SendCommandMessage` requires `project_id`, `command`, and `session`. A payload missing `session` must fail (the comment says session is required per command). Also verify an empty `command` string is accepted or rejected per the intended contract. Document whichever is decided.
  WHY: Prevents a command being dispatched without a target session, which would be ambiguous.
  TIER: pure unit.
- WHAT: `AgentInterruptResponseMessage.approved` is a strict bool in intent. Pydantic lax mode coerces `"true"`, `"false"`, `1`, and `0`. Test that `null` is rejected and that the coercion behavior is what is intended (or set `strict=True` and assert rejection).
  WHY: Approving a tool call on a coerced or ambiguous value is a safety-relevant edge.
  TIER: pure unit.
- WHAT: `AgentInterruptResponseMessage.agent_run_id` is optional and defaults to `None`. A payload omitting it validates, and a payload including it preserves the value.
  WHY: The comment says old clients never send it. This is the backward-compatibility contract.
  TIER: pure unit.
- WHAT: Unknown extra keys are ignored (pydantic default) and do not cause rejection.
  WHY: Forward compatibility with newer clients. Document it as intended behavior.
  TIER: pure unit.

### Outbound message serialization (`ReceiveCommandOutputMessage`, `ConsoleSessionCreatedMessage`, `ConsoleSessionClosedMessage`, `CreatedKaliUserMessage`, `KaliCreationStageMessage`, `KaliContainerActiveMessage`, `ModelPullingUpdate`, `AgentMessage`, `AgentInterruptRequest`, `AgentRunStatus`, `AgentRunTimer`, `AgentContextUsage`, `AttackVectorUpdate`, `TestSessionUpdate`)
- WHAT: `ReceiveCommandOutputMessage.output` with the empty string `""`, a string containing `\x00`, newlines, quotes, and non-ASCII characters round-trips through `model_dump_json()` and back with identical content.
  WHY: Terminal output from Kali is arbitrary bytes-as-text. A serialization bug here corrupts the console display. Use a single parametrized test over the edge values.
  TIER: pure unit.
- WHAT: `AgentInterruptRequest.tool_calls` accepts `[]`, and accepts a list of dicts with nested values. Assert `list[dict]` rejects a non-dict element like `"x"`.
  WHY: The tool-call payload is opaque, so this is the only validation on it.
  TIER: pure unit.
- WHAT: `AgentContextUsage` with `agent_run_id=None` and `role=None` (old-client shape) still serializes to JSON containing those keys as `null`.
  WHY: The comment says this is kept wire-compatible. Dropping the keys would break clients that check for them.
  TIER: pure unit.
- WHAT: `AgentContextUsage.used_tokens` and `context_window` reject floats with fractional parts (e.g. `1.5`) and negative values if negatives are invalid. Decide the contract. Note that `int` in lax mode accepts `"123"` and `1.0`.
  WHY: Token counts come from computed floats in some call paths. A `1.5` would cause a dropped broadcast.
  TIER: pure unit.
- WHAT: `WebSocketError.message` is `Optional[str]` with no default, so it is required but nullable. Test that `{"code": "x"}` (missing `message`) fails and `{"code": "x", "message": None}` passes. Also check how `OutboundMessage.error` serializes when unset (`null`).
  WHY: Error frames must consistently include the key or the client parser breaks.
  TIER: pure unit.
- WHAT: Nested models serialize fully: `AgentMessage.log` (`AgentLogResponse`), `AgentRunTimer.run` (`AgentRunResponse`), `AttackVectorUpdate.vector` (`ResponseAttackVector`), and `TestSessionUpdate.session` (`TestSessionResponse`). Assert the serialized JSON contains the nested keys, not a repr or a stringified object.
  WHY: Pydantic serialization of nested response models is the main thing these broadcast messages depend on. Keep to one test per message type; do not re-test the schema internals.
  TIER: pure unit.
- WHAT: `KaliCreationStageMessage.stage` only accepts the values of the `KaliCreationStage` enum. An unknown stage string must fail validation.
  WHY: Prevents a typo in a new stage from being broadcast as an invalid frame.
  TIER: pure unit.
- WHAT: `ModelPullingUpdate.progress` (`OllamaDownloadProgress`) round-trips with its numeric fields intact, including `0` and `total=None` if that field is optional.
  WHY: Progress bars break silently on wrong numeric types.
  TIER: pure unit.

### `WsTypes` enum
- WHAT: Every `WsTypes` member used by a message class exists, and every member is either used or intentionally unused. Currently `WsTypes.OllamaDownloadProgress` and `WsTypes.WebSocketMessage` are not referenced by any outbound message class (the latter is only used in the base guard). Decide whether `OllamaDownloadProgress` is dead.
  WHY: A stale enum member misleads clients and reviewers.
  TIER: pure unit.
- WHAT: `WsTypes` string values match their member names. This matters because `self.hooks` keys rely on enum hashing equal to the validated string.
  WHY: The registry dispatch is implicitly coupled to this invariant.
  TIER: pure unit.

---

## websocket/__init__.py
- WHAT: `from src.websocket import ws_registry` and the message classes import without circular-import errors when the package is imported first, and `ws_registry` is the same object as `src.websocket.websocket_registry.ws_registry`.
  WHY: The star-import plus singleton re-export is the public surface other modules depend on.
  TIER: pure unit (import-level test).
- Note: `from .websocket_messages import *` has no `__all__`, so it leaks `BaseModel`, `Literal`, `Enum`, `Optional`, `Type`, `Union` into the package namespace. Harmless but worth a note; no test needed.

---

## utils/exceptions.py
- WHAT: Each exception stores its extra field (`project_id`, `target_id`, `model_name`, `session_id`) and that field is readable after catch. This is the only real behavior in the file.
  WHY: Callers in routers map these to HTTP responses using those attributes (about 42 raise/catch sites across the backend).
  TIER: pure unit.
- Low value otherwise. Attribute-echo tests on every class would be tautological. Recommend at most one parametrized test covering the subclassing and attribute contract, and leave behavior checks to the router-level tests that actually consume these exceptions.
- Inconsistency (not a bug): `DurationNotDefinedInTarget` carries no extra attribute, unlike the others. Acceptable, but a test that asserts the attribute pattern would need to exclude it.

## utils/__init__.py
- Empty file. No tests.

---

## Testability blockers

1. Global singleton: `ws_registry = WebSocketRegistry()` at import time. Tests must instantiate fresh registries. Hooks registered at import by `agent_service.py:117` and `kali_user.py:275-281` pollute the singleton if it is ever used in tests.
2. Process-global mutable registries: `REGISTERED_INBOUND_MESSAGES` and `REGISTERED_OUTBOUND_MESSAGES` are appended by `__init_subclass__`. Any test that defines a message subclass (for the guard tests) permanently adds it to these lists and can affect later assertions. Tests need a fixture that snapshots and restores both lists, or the guard tests must run in a subprocess.
3. Unions frozen at import: `InboundTrafficUnion` and `OutboundTrafficUnion` are computed once. Test-defined subclasses will not appear in the union, so they cannot be validated through `ws_registry`'s adapter.
4. `print()` used for all logging (`print(f"Got message: {message}")` logs full message bodies, including `SendCommandMessage.command`). Tests must use `capsys`. There is no injectable logger. The print of full message bodies may also be a data-exposure concern in production logs.
5. Hard-coded `asyncio.create_task` for hooks: hook completion cannot be awaited from the test. Tests need `await asyncio.sleep(0)` or a polling helper, and handler failures cannot be asserted directly without patching `asyncio.create_task` or the task's exception handler.
6. `connect()` couples `accept()`, `iter_text()`, validation, dispatch, and cleanup in one method. Testing requires a fake WebSocket exposing `accept`, `iter_text` (async generator), `send_text`, and `client`. Feasible with a small fake class, but the fake must mirror starlette's `iter_text` swallowing `WebSocketDisconnect`.
7. `send_message` swallows all exceptions per socket and does not return failure info. There is no way for a test (or caller) to learn which sockets failed beyond the printed log and the resulting removal from `active_sockets`.
8. Package import cost: `websocket_messages.py` imports `src.schemas`, which imports the whole schema package (project, target, vulnerability, agent run, attack vector, kali, ollama, test session). Pure message tests therefore pull in every schema module. Not a blocker, but it means a schema import error breaks all websocket tests.
9. No `__all__` in `websocket_messages.py`, so star-import semantics are implicit. Not a blocker.
