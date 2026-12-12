# Crawler report: `momos_store.ts`, `websocket_client.ts`, `tools.ts`, `types.ts`

Files read in full: `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/store/momos_store.ts` (534 lines), `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/websockets/websocket_client.ts` (137), `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/tools.ts` (134), `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/types.ts` (46).

## Headline findings (probable real bugs)

- **websocket_client.ts has no reconnect logic.** There is no `onclose` or `onerror` handler after open. If the initial connect fails, the singleton stays cached with `active_socket` undefined and never retries. `active_socket` also keeps pointing at a closed socket after a drop.
- **Hook errors escape the try/catch.** Dispatch uses `handlers.forEach(async cb => await cb(msg))`, so a throwing hook becomes an unhandled rejection rather than being logged.
- **tools.ts `refreshInstalledModels` wipes state on API error.** `getInstalledModels` returns `[]` on error, so `installed_models` is cleared. `refreshDownloadableModels` preserves its previous value on error. The two are inconsistent, and a transient failure makes `isInstalled()` return false for every model.
- **types.ts `isAddressValid` accepts out-of-range IPv4.** `"256.0.0.1"` and `"999.999.999.999"` pass via `domainPattern`, because all-digit labels match its alphanumeric class.
- **`updateTarget` with an unknown id** does `this.targets[-1] = target`. That sets a `"-1"` property on the array, silently succeeds, and adds nothing.
- **Download queue bugs.** (a) An `error` ModelPullingUpdate leaves a zombie queued entry and its hook forever. (b) Calling `loadQueue` twice duplicates entries and hooks, because `_downloadModelHook` has no dedupe. (c) A success message that arrives before `downloadModel`'s 202 resolves leaves the entry stuck forever.
- **Snapshot-overwrites-live-update race.** `loadRunningTarget`, `loadAttackVectors` and `loadSessions` replace state with a request snapshot. Hook updates that arrive while the request is in flight are lost.
- **Partial deletes.** `deleteProject` and `deleteTarget` leave `sessions`, `running_targets`, `project_settings`, `attack_vectors` and `session_detail` entries behind.
- **`getQueueObjectCompletion` `"done"` branch looks unreachable.** No scoped file ever writes `"done"`. The hook writes `progress.status`, which Ollama reports as `"success"`, and that entry is removed anyway. Verify what the backend emits before writing a test for it.

---

## momos_store.ts

Tier note: getters are pure logic. Actions need a mocked `@/api` module and a mocked `@/websockets/websocket_client` module, whose `add_hook` should capture callbacks so tests can fire messages manually.

### Module-level hook registration (`registerRunningTargetHook`, `registerAttackVectorHook`, `registerTestSessionHook`) - mocked dependency

- `AgentRunStatus` with `running: false` sets `running_targets[pid]` to `null`. With `running: true`, it sets `target_id`. WHY: this drives the run indicator, and an inverted ternary would break it silently.
- `AgentRunStatus` with `error` set is ignored and leaves state unchanged. WHY: the error envelope must not clear a running target.
- `AttackVectorUpdate`: an unknown vector id appends. A known id replaces in place and keeps its index. WHY: duplicate rows or reordering would show up in the UI.
- `AttackVectorUpdate` for a target whose list was never loaded creates a one-element list. Characterize this partial state. WHY: a later `loadAttackVectors` must overwrite it, not merge with it.
- `TestSessionUpdate`: a new session is prepended (newest-first). An existing one is replaced in place. An open `session_detail` is merged with `update.session` while `vector_counts` and `vulnerability_count` are preserved. WHY: History ordering and the detail header depend on this.
- `TestSessionUpdate` does not check the active `loadSessions` filters. A live update for a non-matching session is inserted anyway. Verify whether this is intended. WHY: the filtered list would show rows that do not match.
- Singleton guard: calling `loadRunningTarget` (or the attack-vector or session loader) twice calls `add_hook` only once. Assert on the `add_hook` spy count. WHY: duplicate hooks would double-write. The guard flag is module-level (see blockers).
- All three hooks return early on `message.error`.

### getQueueObjectCompletion (getter) - pure logic

- No queue entry for the model returns `{0,0}`.
- `last_progress` null returns `{0,0}`, even when status is `"done"`. This pins the check order.
- `completed` or `total` null or undefined returns `{0,0}`. `completed: 0` with `total > 0` must return `{0,total}`, because the code uses `== null` and a falsy-check regression would break it.
- Status `"done"` returns `{1,1}`. This only matters if the backend emits `"done"` (see headline).
- In-progress returns `last_progress.completed` and `total`.
- Duplicate entries for one model: the first match wins.

### Simple getters (`getProjects`, `getProjectsTargets`, `getRunningTarget`, `getProjectSettings`, `getAttackVectors`, `getSessions`, `getSessionDetail`) - skip, except one pure test that unknown keys return `null` or `[]` via `??`.

### reloadProjects - mocked dependency

- `response.status !== 200` throws and leaves `projects` unchanged.
- 200 with `data` undefined sets `projects = []`.
- `openedProject` is set to the first project only when it is `""`. If `openedProject` points to a project no longer in the list, it stays stale. Characterize as a likely bug.

### addProject - mocked dependency

- 200 with `data` undefined throws and pushes nothing.
- Success pushes the project and sets `openedProject` only when it was `""`.
- The status check is 200. Verify the backend's create-route status. A 201 would make this always throw. Write the test against the real status.

### deleteProject - mocked dependency

- Non-204 throws and leaves state unchanged.
- 204 removes the project, its targets and `cmd_outputs[pid]`.
- If the deleted project was `openedProject`, it moves to the first remaining project or `""`. Deleting a different project leaves `openedProject` alone.
- Characterize the leftover `sessions[pid]`, `running_targets[pid]`, `project_settings[pid]`, `session_detail` and `attack_vectors` for its targets.

### loadTargets - mocked dependency

- Non-200 throws and leaves `targets` unchanged.
- Appends, and a second load of the same project does not duplicate.
- Existing target with the same id but a changed name in the response is not updated (the old object is kept). This is a stale-data bug.
- Duplicate ids within one response are both appended, because dedupe only checks prior state.
- Loading project B keeps project A's targets.

### addTarget2Project - skip beyond one non-200 throw test.

### updateTarget - mocked dependency

- Non-200 throws and leaves `targets` unchanged.
- Known id: the store is updated with the argument, not the server response. Characterize that server-normalized fields are dropped.
- Unknown id: `index === -1`, so `this.targets[-1] = target` runs. Assert that the array length is unchanged and no element was added. Likely bug.

### deleteTarget - mocked dependency

- Non-204 throws.
- 204 removes only that target. Characterize that `running_targets` (if this target was running) and `attack_vectors[tid]` are left behind.

### loadRunningTarget - mocked dependency

- `result.error` or `data` undefined throws and leaves `running_targets` unchanged.
- `running: true` with `target_id` missing sets `null`. `running: false` sets `null` regardless of `target_id`.
- Race: fire `AgentRunStatus` while the request is pending, then resolve with a stale snapshot. Assert whichever behavior is intended and document the lost update.

### loadAttackVectors - mocked dependency

- Error or undefined data throws. Previously loaded vectors are kept.
- Success replaces the whole array.
- Race with `AttackVectorUpdate` arriving mid-request: the snapshot overwrites the live update.

### loadSessions - mocked dependency

- Error throws and keeps the old `sessions[pid]`. If the user changed filters and the request failed, the old list appears under the new filter controls. Characterize.
- Filters are passed as `query`. Assert that unset filters are sent as undefined (not the string `"undefined"`). This depends on the generated client, so verify it.
- Success replaces the list (no merge).

### loadSessionDetail - mocked dependency

- Error throws and writes nothing to `session_detail`.
- Success writes `session_detail[id]` and returns the same object.

### deleteSession - mocked dependency

- Non-204 throws and leaves state unchanged.
- 204 removes `session_detail[id]` and the session from every project's list, not only the current one. Keep other sessions in all lists.

### pushCmdLine / clearCmdLines - pure logic

- `pushCmdLine` lazily creates the project and session buckets and appends in order. `user` may be omitted.
- `clearCmdLines` on a missing project or session does not throw, and removes only the target session.

### loadQueue / _downloadModelHook / downloadModel - mocked dependency (fake timers needed for `Date.now`)

- `loadQueue`: a `null` `current` is skipped. Each queued model gets one entry and one hook.
- `loadQueue` called twice creates duplicate entries and duplicate hooks. The expected result is one entry per model. This currently fails, which is a bug. Use this as a regression test.
- `loadQueue` with `data.queue` undefined throws a TypeError from the spread (not caught). Low priority.
- `loadQueue` error or undefined data throws and leaves the queue unchanged.
- A progress message for another model is ignored.
- `completed: 0` is dropped by the truthy check, so status stays `"queued"` and `last_progress` stays null. Characterize as possibly wrong, since the getter uses `== null`.
- `message.error`: `console.error` is called, but the entry stays queued and the hook is not deleted. Assert that a zombie entry remains. Also note that every active hook logs the same error, because error messages carry no model name.
- Matching success message removes all entries with that name and calls `hook.delete()`. Other models are untouched.
- `downloadModel`: non-202 or `error` throws and adds no entry and no hook. 202 adds a queued entry and a hook.
- Race: fire the success message inside the mocked `downloadOllamaModel` before it resolves. The entry is added after success and never removed. Likely bug, depending on backend ordering.

### Skip: `setProjectSettings` (plain setter), constants.

---

## websocket_client.ts

Tier note: everything here is a mocked dependency on a global `WebSocket` stub. The class is not exported, so even the pure hook-map logic is reachable only through `useWebSocketClient()`, which constructs the singleton and calls `new WebSocket("/ws/client")`. The stub must provide a static `OPEN` (the code compares against `WebSocket.OPEN`) and a controllable `readyState`.

### getInstance / connect (connect logic)

- Success: resolves on `open`. `onmessage` is attached only after open.
- Failure before open: `error` rejects. `getInstance` logs it. A second `useWebSocketClient()` returns the same instance and does not construct another `WebSocket`. This pins that there is no retry.
- Post-open `close` or `error`: no listener exists, so nothing happens. `active_socket` stays at the closed socket, and no new `WebSocket` is constructed. This is the absence of reconnect logic.
- Future reconnect tests (not yet testable): hooks survive a reconnect because they live on the instance, and listeners attach to the new socket.

### send_message / isSocketActive - mocked dependency

- `active_socket` undefined throws "not created".
- `readyState` CONNECTING, CLOSING or CLOSED each throw, and the message includes the numeric state.
- OPEN calls `socket.send` with `JSON.stringify(message)`.
- After a close, `isSocketActive()` is false and `send_message` throws. This covers the stale-socket case.

### onmessage dispatch - mocked dependency (await microtasks before asserting)

- Valid JSON with a known type calls each registered hook once with the parsed object.
- Unknown type: no hook runs, no throw.
- Malformed JSON: `console.error("Failed to parse...")`, no hook called, no rethrow.
- JSON `null`, a number, a string, an array, an object without `type`, or a non-string `type` (including `"0"` and `false`): `console.warn("Received malformed message")`, no hook called.
- Types `"constructor"`, `"toString"` or `"__proto__"`: `this.hooks[type]` resolves to an `Object.prototype` member. `handlers.forEach` is not a function, so a TypeError is caught and logged as a parse failure. Treat these as unknown types. Low severity, but real.
- A hook that throws, synchronously or asynchronously, does not stop the other hooks for the same type. The error is not caught by the try/catch and surfaces as an unhandled rejection. Likely bug.
- Out-of-order: a slow async hook for message 1 can finish after message 2 is processed. There is no sequencing guarantee. Characterize.
- A hook removed during dispatch is still called for the in-flight message (dispatch iterates a snapshot). Low priority.

### add_hook / remove_hook / hook_exists - mocked dependency (stub needed only to construct)

- `add_hook` adds to the type array and returns `{delete}`. `delete` removes only that callback.
- The same function reference added twice warns and returns `undefined`. Callers doing `add_hook(...)!.delete()` would get a TypeError. The store uses `hook?.delete()`, so this pins that usage.
- Store closures are new each call, so the dedupe does not protect against duplicate store registrations. This is why `_downloadModelHook` needs its own guard.
- `remove_hook` on an unknown type or callback is a no-op and does not create a key.

---

## tools.ts

Tier note: `refresh*` methods are mocked dependencies on `@/api`. Getters and `isInstalled` are pure logic after seeding `.value` on the exported singleton's refs.

### AIModelsManager.refreshDownloadableModels - mocked dependency

- `result.error`: `console.error`, `downloadable_models` unchanged (the previous list is kept). Characterize as intended.
- `result.data` undefined with no error: `console.error`, state unchanged.
- Success replaces `downloadable_models` with `data.models`. A second success replaces and does not append.
- `data` without a `models` key sets the ref to `undefined`. Then `getRecommendedAgentModels`, `getRecommendedParsingModels` and `getModelsByFamily` throw a TypeError. Test this crash surface.

### AIModelsManager.refreshInstalledModels / private getInstalledModels - mocked dependency

- Success replaces `installed_models`.
- API error after a populated list sets `installed_models` to `[]`. High priority. This differs from the downloadable path. `isInstalled()` then returns false for all models on a transient failure.
- `data` undefined: same wipe.
- A rejected promise (network failure, not `result.error`) propagates out of `refreshInstalledModels` and leaves `installed_models` unchanged.

### AIModelsManager.initialize - mocked dependency

- With error results (not rejections), both refreshes run.
- If `refreshDownloadableModels` rejects, `refreshInstalledModels` never runs, so installed state goes stale. Assert call order and the short-circuit.

### getRecommendedAgentModels / getRecommendedParsingModels - pure logic

- Filters by exact `recommended === 'agent'` or `'parsing'`. Models with other, null or undefined values are excluded. Order is preserved.
- Empty list returns `[]`. The source array is not mutated.
- One parametrized test covers both methods.

### getModelsByFamily - pure logic

- Groups by `family`, preserving first-appearance order of families and model order within each group.
- A model with a missing or empty `family` becomes the key `"undefined"` or `""`. Pins behavior; a fallback group may be intended.
- Empty input returns `{}`.

### isInstalled - pure logic

- Exact name match. False before any refresh and for an empty list.
- Name-format mismatch: Ollama installed names usually carry a tag such as `":latest"`. If downloadable names lack tags, `isInstalled` returns false for installed models. Verify the backend format and pin it.
- Integration gap: nothing in the scoped files refreshes `installed_models` after a download completes in the store. `isInstalled` stays stale until `initialize()` runs again.

### Skip: `TOOLS_KEYS`, `tools`, `user_settings`, `USER_SETTINGS_KEYS` (static data, tests would be tautological), and the `getInstance` identity check.

---

## types.ts

Tier note: all pure logic.

### isAddressValid

- `undefined` and `""` return true (optional field). `"   "` returns false (truthy, invalid).
- Valid IPv4 `"192.168.0.1"`, `"0.0.0.0"`, `"255.255.255.255"` return true.
- Out-of-range IPv4 `"256.0.0.1"` and `"999.999.999.999"` return true through `domainPattern`. Likely bug if this function validates IP fields.
- `"1.2.3"` returns true through `domainPattern`, though it is not a valid IPv4.
- Leading zeros `"192.168.001.1"` are accepted by `ipv4Pattern` (`[01]?[0-9][0-9]?` matches `"001"`). Decide whether to reject them.
- `"1.2.3.4."` returns false (anchored).
- IPv6 `"::1"`, `"::"`, `"2001:db8::1"`, `"fe80::1%eth0"`, `"::ffff:192.0.2.1"`, `"1:2:3:4:5:6:7:8"` return true. `"12345::"`, `"1:2:3:4:5:6:7:8:9"` and `"1::2::3"` return false.
- Domains `"example.com"`, `"a-b.c_d.org"`, `"localhost"` return true. `"-foo"` returns true (no hyphen-edge check). `"foo..bar"`, `"http://x.com"` and `"x.com/path"` return false.
- The `{2,11}` TLD constraint is redundant, because the middle group already accepts any label. `"a.abcdefghijklmnop"` returns true. The `(?!:\/\/)` lookahead is also redundant.

### getTarget

- IPv4 is preferred over IPv6. Falls back to IPv6 when IPv4 is empty or null. Returns `""` when both are missing.
- A domain-only target returns `""`, because the domain line is commented out. Pin it, since the list would show a blank for such a target.

### Skip: type aliases and `SEVERITY_LEVELS`. An optional contract test could compare `SEVERITY_LEVELS` with the backend `SEVERITY_SCORES` keys in `vulnerability_scheme.py`. That needs a backend read and is outside this scope.

---

## Testability blockers

1. **momos_store.ts module-level flags.** `runningTargetHookRegistered`, `attackVectorHookRegistered` and `testSessionHookRegistered` are never reset. Each registration binds to the WebSocket client returned on the first call. Without `vi.resetModules()` and a fresh import per test, a later test's hook is silently never registered on the new mock, so results depend on test order.
2. **websocket_client.ts singleton and class not exported.** Only `useWebSocketClient()` is exported, and it constructs `WebSocketClient.instance` (private static) and immediately calls `new WebSocket("/ws/client")`. The singleton cannot be reset. The global `WebSocket` stub must exist before the first call and must include a static `OPEN` (the code compares against `WebSocket.OPEN`). Recommend exporting the class or adding a reset helper.
3. **tools.ts singleton created at import.** `export const aiModelsManager = AIModelsManager.getInstance()` runs at module load. The class is not exported and the constructor is private. The refs persist across tests, so tests need `vi.resetModules()` or manual `.value = []` between cases. Recommend exporting the class or a reset helper.
4. **Async hook dispatch.** The `async forEach` means tests must flush microtasks (for example `await flushPromises()`) after firing a message before asserting.
5. **Result-object mock shape.** Store actions expect `{data, error, response: {status}}`. Checks are inconsistent: some use `response?.status`, others only `error`. Mocks must return the right shape per action or tests pass for the wrong reason. A shared mock factory helps.
6. **`Date.now()` in the download queue.** `download_start`, `last_update_time` and the queue-entry timestamps need fake timers.
7. **Behavior signalled through console.** Several branches only log (`console.error`, `console.warn`). Tests need console spies and should assert on state where possible.
8. **Pinia lifecycle.** Hooks call `useMomosStore()` at message time, so a test must have the right active Pinia when it dispatches a message. Replacing Pinia between tests while old hook closures stay registered will leak state.
9. **Relative WebSocket URL.** `"/ws/client"` may throw or resolve against the test origin in jsdom or happy-dom. Stub `WebSocket` globally in test setup.
10. **`@/api` barrel mock.** Store and tools import named functions from `@/api`. Use `vi.mock("@/api", ...)` with only the functions the test needs, and keep the rest as real exports so type-only imports still resolve.
