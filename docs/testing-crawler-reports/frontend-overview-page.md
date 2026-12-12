# Crawler report: `dashboard/src/components/OverviewPage/*`

All seven files read in full: AgentLogs.vue (295 lines), AgentRunButton.vue (771), AttackVectors.vue (219), Overview.vue (58), TargetSettingsDialog.vue (489), Targets.vue (253), UserConsole.vue (954). Two claims were checked against out-of-scope code. `reusable/Dialog.vue` uses `<Teleport to="body">`, so the delete-confirm click in Targets.vue does not bubble into the row's wrapper div; that is not a bug. `websockets/websocket_client.ts` `hook_exists` uses reference equality (`cb === callback`), and `add_hook` returns a `{delete}` handle; this confirms the hook-leak finding below.

Tier key: [pure] = extractable function, no mount needed. [component] = needs @vue/test-utils mount plus mocked `@/api`, `useMomosStore`, `useWebSocketClient`, and `vue3-toastify`.

---

## AgentRunButton.vue

Test targets:
- **Hold-to-finish fires exactly once at 3s.** Press, advance fake timers to 3000ms, and assert `finishAgent` is called once. The following click must be swallowed by `longPressTriggered` and must not call `pauseAgent`. [component, fake timers + rAF/performance stub]
  - WHY: double finish, or a stray pause after finish, would corrupt run state.
- **Release at 2.9s is a plain click.** Assert `finishAgent` is never called and the click calls `pauseAgent` (running) or `startAgent` (paused). [component]
  - WHY: confirms the threshold boundary, which is the core gesture contract.
- **Reveal delay of 150ms.** A press released before 150ms must never set `isHolding` (no ring, no stop icon). A press held past 150ms must set it. [component]
  - WHY: this is the explicit fix for "every click flashes the hold UI"; a regression reintroduces the flash.
- **Hold is cancelled by an external status change.** Mid-hold, the run status changes from `running` to `interrupted` or `paused` via `AgentRunTimer`. Assert `isHolding` drops and that the 3s timeout does not call `finishAgent`. [component]
  - WHY: the `watch(run.status)` guard plus the timeout's `canHold` re-check is the only protection against finishing an interrupted run.
- **Timeout re-checks status.** Status set to `interrupted` just before the 3s timeout. Assert `finishAgent` is not called and `longPressTriggered` is not set, so the next click is not swallowed. [component]
- **Stale `longPressTriggered` after an off-button release.** Force the 3s timeout to fire, release the mouse outside the button (only `mouseleave`), then dispatch a keyboard-triggered `click`. Current code swallows that click (the flag is only cleared on next mousedown or on consumption). Write this test to pin the intended behavior and decide whether it is a bug. [component] WHY: a keyboard activation silently ignored.
- **`handleClick` routing.** `paused` calls `startAgent`. `running` calls `pauseAgent`. `interrupted` calls `pauseAgent`, which must be a no-op because of the `handlePause` status guard (assert no API call). [component]
- **`handleStart` error path.** A failed `startAgent` result sets `isBuilding` back to false and calls `toast.error` with `detail` when present, otherwise with the `targets.agent_start_failed` key. [component]
- **`handleStart` success leaves the build spinner on.** `isBuilding` stays true after a successful `startAgent` until an `AgentRunTimer` or `AgentMessage` for the target arrives. Assert that, and assert that there is no timeout fallback (pins current behavior). [component]
  - WHY: if the backend never emits a confirming message, the button is stuck in a disabled spinner with no recovery.
- **Start gating.** In `timer` mode with `task_duration` null or 0, the button is disabled and shows `timer_off`. In `until_vectors_checked` mode with no duration, start is enabled. [component]
- **Hold availability.** `canHold` is true only for `running` and `paused`. Assert the hold handlers are no-ops for `interrupted`, `finished`, `failed`, and null. [component]
- **`onRunTimer` root-run filter.** Accepts `single_agent` and `orchestrator`. Ignores `scouting`, `pentesting`, and `reporting` (must not change displayed status). Ignores other `target_id`. Pin the behavior for a message with `role` null or undefined (currently accepted as root). [component]
- **Pending-interrupt card lifecycle.** An `AgentRunTimer` with a non-`interrupted` status for the run removes its pending card. An `interrupted` status keeps it. [component]
- **Interrupt approval.** Approve or deny sends `AgentInterruptResponse` with the correct `agent_run_id`, `approved`, `project_id`, and `target_id`, and removes only that entry. [component]
- **`onInterruptRequest` upsert.** A second request with the same `agent_run_id` replaces the entry (no duplicate). A missing `agent_run_id` falls back to `target.id`. [component]
- **Interrupt render for `request_port_access`.** `portAccessArgs` fills port/protocol/reason. Missing fields render as empty strings. Other tool names fall back to `toolCallCommand`. [pure after extraction: `portAccessArgs`, `toolCallCommand`]
  - Also: `toolCallCommand` returns `JSON.stringify(args)` when there is no `command` key. Assert this, and assert that a non-object `args` does not throw.
- **`formatHms` edge cases.** `formatHms` returns a string built from `Math.round(totalSeconds)`. Check negative input (clamps to 00:00:00), fractional input (rounds), and `NaN` input. The `NaN` case currently produces `"NaN:NaN:NaN"` on the display if `remaining_seconds` is missing; decide whether to pin or fix it. [pure after extraction]
- **`remainingSeconds` and `elapsedSeconds`.** Running: remaining decreases with `displayNow`, clamps at 0. Elapsed increases. Non-running: both return the stored `remaining_seconds` unchanged. [component with controlled `displayNow` via fake timers]
- **Safety-cap tooltip suffix.** In `until_vectors_checked` with a `safety_cap_duration`, `holdTooltipMessage` appends `(HH:MM:SS to_safety_cap)`. It clamps at 00:00:00 once elapsed exceeds the cap. With no cap, no suffix. [component or pure after extraction]
- **`update:status` emit.** Emits `null` immediately on mount, then each status transition. Targets.vue relies on this for its busy-guard map. [component]
- **Unmount clears timers and rAF.** Start a hold, unmount, then advance timers. Assert no `finishAgent` call. [component]

Testability notes:
- The `@mousedown` and `@mouseup` hold logic is inline in the component, not in a composable. Extracting `useHoldToFinish({durationMs, revealDelayMs, onComplete, canHold})` would make it testable without mounting.
- `performance.now` and `requestAnimationFrame` must be stubbed explicitly. Do not rely on fake-timer defaults.

---

## AgentLogs.vue

Test targets:
- **`activeAgents` filter and sort.** Only `running` and `interrupted` count as active. `paused`, `finished`, and `failed` are excluded (the paused exclusion is documented intent). Sort order is `single_agent`, `orchestrator`, `scouting`, `pentesting`, `reporting`, then by `agentRunId`. An unknown role sorts to -1, i.e. first. [pure after extraction of the computed]
- **`agentRowLabel`.** Known role maps to its label. Unknown role falls back to the raw role string. Null role gives `?`. The run id is truncated to 8 characters plus an ellipsis. [pure]
- **Singular and plural count label.** `active_agent_count_one` is used when the count is 1. `_other` is used otherwise. [component]
- **`onAgentMessage` filtering.** Ignores messages with `error`. Ignores other `project_id`. Appends otherwise. [component]
- **`onAgentRunStatus`.** Sets `isRunning` from `running`. Ignores other projects and error messages. [component]
- **`onContextUsage`.** Ignores messages without `agent_run_id`. Keys by `agent_run_id`. Renders `ContextUsageRing` when usage is present and `—` when absent. [component]
- **`onAgentRunTimer` upserts all runs in the project.** Sub-runs must be tracked, not only the root. Other-project messages are ignored. A finished or failed run disappears from `activeAgents`. [component]
- **`watch(activeTargetId)` reset semantics.** A null target clears `runStatuses` and `runUsages`. A new target replaces `runStatuses` from `getTargetAgentRunTree` and clears `runUsages`. [component]
  - Race: if the REST tree for target A resolves after the target has switched to B or null, its stale result overwrites the state. Write a test with a deferred promise to confirm and decide the fix. [component]
  - WHY: a finished run could show as active in the HoverMenu indefinitely.
- **`loadLogs` snapshot race.** A WS `AgentMessage` arriving while `getProjectAgentLogs` is in flight gets pushed and then overwritten by the REST snapshot, so it can be dropped or duplicated (it may or may not be in the snapshot). Write a test with a deferred response. [component]
- **Stale logs during project switch.** `loadLogs` does not clear `logEntries` before the fetch. Assert the previous project's entries remain visible until the new response arrives (pins behavior). [component]
- **Stale i18n labels.** `ROLE_LABELS` and `RUN_ROLE_LABELS` are computed once at setup via `$t`, so they do not update on a locale switch. Test: change locale, then check that the HoverMenu row label updates. Expected to fail today. [component]

Testability notes:
- Hook callbacks are closures captured at `onMounted`. Tests must capture them via a mocked `ws_client.add_hook` and call them directly.
- `onUnmounted` has no hook removal (see the defect list below).

---

## AttackVectors.vue

Test targets:
- **Column bucketing.** Each vector appears in exactly one column matching its status. A status not in `COLUMNS` is silently dropped. Test that every member of the `AttackVectorStatus` union has a column (fails if the backend adds a status). [pure after extraction of `vectorsFor`]
- **Data-driven vs live mode switch.** `isDataDriven` is `props.vectors !== undefined`. Passing `[]` gives data mode. Omitting or passing `undefined` gives live mode, which reads the running target's vectors from the store. Test that a caller passing `undefined` transiently (e.g., while loading) falls back to the live store board. [component]
  - WHY: History's SessionDetail could display the currently running target's vectors instead of the historical session.
- **Click emits only in data mode.** `select-vector` is emitted in data mode and not in live mode. Live mode must not call `loadAttackVectors` on click. [component]
- **Empty state.** Data mode with `[]` shows `emptyText` when provided, otherwise `no_running_target`. Live mode with no `displayTargetId` shows `no_running_target`. [component]
- **`displayTargetId` persistence.** After a run ends (`runningTargetId` becomes null), the board stays on the last target. A new run on a different target switches the board. A project switch with nothing running resets to null. [component]
- **Reported icon.** `task_alt` shows only when `linked_vulnerability_id` is set. [component]
- **Severity class.** `tested_vulnerable` gets `severity-critical` on both header and cards. Other columns get `text-gray` on the header. [component]
- **Column counts.** The count badge matches the filtered length, including after the store updates. [component]

Testability notes:
- `store.getAttackVectors`, `store.loadAttackVectors`, and `store.getRunningTarget` are reactive store getters. Tests need a real or fake Pinia store with reactive state.
- The component has no WS subscription. Live status changes depend entirely on store internals (outside this scope). Tests should assert reactivity to store mutations, not WS messages.

---

## Overview.vue

Test targets:
- None worth writing. It is a layout shell that composes four children with CSS. The only test would be a shallow mount asserting child presence, which is low value.
- Dead code: `const target = ref<string>()` and the `ref` import are unused. Flag for cleanup.

---

## TargetSettingsDialog.vue

Test targets:
- **`isFormValid` rules.** Empty name is invalid. Invalid `ipv4` or `ipv6` (pattern from `@/types`) is invalid, while empty is allowed. In `timer` mode, `task_duration` of 0 or negative is invalid, while null is valid. In `until_vectors_checked` mode, `safety_cap_duration` of 0 or negative is invalid, `task_duration` is ignored, and null cap is valid. [pure after extraction]
- **Ports sanitization (`updatePorts`).** Non-digit characters are stripped. Ports 0 and above 65535 are filtered out. Duplicates are removed. Typing `80-443` becomes `80443`, which is out of range and filtered. [pure after extraction]
  - Mismatch to pin: `arePortsInvalid` flags the input red for invalid ports, but `updatePorts` has already dropped them from `localTarget.ports`. So `isFormValid`'s port check is effectively unreachable from the UI, and the save proceeds silently without the invalid ports. Decide the intended behavior and test it.
- **Duration parsing (`durationInput` watcher).** `1:30` gives 5400. `0:00` gives 0, which is flagged invalid and not saved. Empty gives null. `1:75` (minutes > 59) is ignored: the stored value stays at the previous number, and there is no red flag. Blur reformats the display to the stored value. `-1:00` gives negative seconds, which is flagged. `1e3:00` is accepted by `Number()` (1000 hours). [pure after extraction of the parser]
- **Safety-cap parsing** mirrors duration parsing, but blank means null, which is meaningful (unbounded). Test blur-reformat: blank stays blank, not `0:00`. [pure]
- **IPv4 keystroke sanitizer (`handleIPv4Input`).** Strips non-digit and non-dot characters. Caps each octet at 3 digits. Clamps values above 255 to `255`. Limits to 4 segments. A trailing dot after 4 segments is dropped, so it cannot be typed. [pure]
- **IPv6 sanitizer.** Hex and colon only. Max 8 segments, max 4 chars each. [pure]
- **Debounced save.** Edit, advance 1000ms, assert `store.updateTarget` called once with the final state. Multiple edits within 1s collapse to one call. Invalid form does not call `updateTarget`. [component, fake timers, mocked store]
- **Save skipped while the target is running.** `store.getRunningTarget === target.id` suppresses the save silently. Test that no feedback is shown (pins behavior). [component]
  - Gap: the guard checks only `getRunningTarget`, not `paused` or `interrupted` as Targets.vue's busy guard does. A paused run's `task_duration` can be overwritten by a save if the status changes while the dialog is open. Test with a paused run status. [component]
- **Close-during-debounce.** The `watch(visible)` comment says "Update target on leave", but the code clears the pending timeout instead. Whether the last edit is saved depends on unmount ordering: Targets.vue's `v-if` unmounts the dialog as soon as `visible` goes false, so the watcher may never fire and the orphaned timer may still save. Test: edit a field, close within 1s, assert the edit is persisted exactly once. Expected to be ambiguous or fail today. [component]
- **Stale local copy.** `localTarget` is snapshotted from props at setup. A store update to the same target (e.g., from another client) is not reflected, and the next debounced save can overwrite it with the stale copy. [component]
- **`run_mode` default.** A target without `run_mode` opens with `timer` selected. Switching to `until_vectors_checked` hides the duration input and shows the cap input. [component]

Testability notes:
- Every validator and sanitizer is a closure inside `<script setup>` and not exported. Extract them to a pure module (e.g., `targetFormRules.ts`) to test without mounting.
- `ipv4Pattern`, `ipv6Pattern`, and `domainPattern` come from `@/types` (not read here). The IPv4/IPv6 validity tests depend on them.
- The domain input handler and template block are commented out (dead code, not tested).

---

## Targets.vue

Test targets:
- **`isTargetBusy` OR-logic.** Busy if `isRunning(t)` (store) OR `runStatusByTarget[t.id]` is in `{running, paused, interrupted}`. A null or unknown status is not busy. Test each combination. [pure after extraction, or component]
- **Settings and delete click guards.** The guard is in the click handler (`!isTargetBusy(t) && ...`), not only in CSS. Test that clicking settings or delete while busy does not open the dialog or set `toDelete`. [component, the CSS `pointer-events: none` is not applied in jsdom]
- **Status map from child emit.** Each row's `AgentRunButton` `update:status` event writes only its own `runStatusByTarget[t.id]`. Two rows do not cross-contaminate. [component]
- **Delete confirm and cancel.** Yes calls `store.deleteTarget(id)` and clears `toDelete`. No clears `toDelete` without calling the store. [component]
- **Settings dialog open and close.** Opening sets `showDialogFor`. The child's `update:visible` false clears it. [component]
- **Project switch reload.** `openedProject` change calls `loadTargets` and `loadRunningTarget`. The same project does not reload (`newProject !== oldProject` guard). [component]
- **Add target** calls `store.addTarget2Project` with the localized new-target name and the opened project id. [component]

Testability notes:
- Depends on child `AgentRunButton` emitting `update:status`. Mount with `shallowMount` and stub the child to emit directly, or use the real child with mocked API.
- `runStatusByTarget` is never cleared on project switch. Harmless because target ids are unique, but a minor leak.

---

## UserConsole.vue

Test targets:
- **Command send guard and pending lock.** `sendCommand` returns early when there is no active session or the session is pending. It sends `SendCommandMessage`, pushes a `user` line to the store, sets pending, and clears the input. [component]
- **Empty command.** Sending a blank or whitespace-only command is currently allowed (no trim or validation). Pin the decision and test it. [component]
- **Pending lock has no timeout.** A `SendCommandMessage` with no `ReceiveCommandOutputMessage` reply leaves the input disabled indefinitely. Test that the input stays locked until a reply, and document the absence of recovery. [component]
- **`onConsoleOutput` ordering.** Pending is cleared before the session-exists check. If the session was already closed, the output is dropped (no revival of a dead tab). A session error pushes an `error` line; success pushes a `cmd` line. [component]
- **`onSessionCreated` and `onSessionClosed`.** Created: appends the session, sets the user's active pointer, pushes an init line. Closed: removes the session, clears its lines and pending flag, and moves the active pointer to the user's remaining session or null if none remain. [component]
- **MAX_SESSIONS enforcement in the UI.** At 5 total sessions the `+` button is disabled (not hidden). `ensureTrackSession` does not create when at the limit. [component]
- **`ensureTrackSession` duplicate-create risk.** `ensureTrackSession` has no in-flight guard. Two calls before `ConsoleSessionCreatedMessage` arrives (e.g., from `check_sessions` at setup and `check_client` after confirmation, or a double radio click) could each send `CreateConsoleSessionMessage`. Test that two calls send only one create. Expected to fail today. [component]
- **Root/momos radio selection.** Selecting a track with no session creates one. Selecting a track that has one points at it (no create). The tab list shows only the selected user's sessions. [component]
- **Hold-to-close session tab.** A 3s hold calls `closeSession` once and suppresses the trailing click. Release before 3s is a plain click that sets the active session. Hold works while the input is pending (not gated). [component, fake timers + rAF stub]
- **Session label.** `sessionLabel` strips the `root-` or `momos-` prefix. Names without the prefix are shown unchanged. [pure]
- **Connect flow state machine.** Priority order is: `client_dict` defined (console), then `loading_dict` true (connecting), then `checking_dict !== false` (checking), then the empty state with a connect button. Test each branch. [component]
- **`createNewKaliUser` failure leaves the spinner stuck.** When `result.data` is falsy, the function logs and returns without resetting `loading_dict[project]`. A network exception is also not caught. The UI shows "connecting" forever. Test that the loading flag clears on failure. Expected to fail today. [component]
- **`onKaliCreated` error path.** Clears loading, shows toast with `message.error.message`, and does not set `client_dict`. [component]
- **`onKaliCreationStage` and `connectingLabel`.** The stage key maps to `console.stage.<stage>`. Without a stage, the label falls back to `console.connecting`. [component]
- **Project switch.** Clears `user_command`, rebinds hooks, calls `check_client` only when no client is cached, always calls `check_sessions`. [component]
- **Deleted-project cleanup.** When a project id disappears from `store.projects`, its entries in `sessions`, `selectedUser`, `activeSessionByUser`, and `pendingCommands` are removed. [component]
- **Hook dedupe on remount.** Mount, unmount, remount. Assert no duplicate handlers (each message appended once). UserConsole handles this correctly with `hook_handles`. [component]
- **Auto-scroll.** A new output line scrolls `terminalRef` to the bottom after `nextTick`. [component, low priority]

Testability notes:
- `ws_client` hook registration returns a `{delete}` handle, so the fake client must return one too.
- `check_sessions` and `check_client` run at setup (before any user action). Mocked API promises must be controlled to test ordering.
- Session-hold timing shares the same rAF and `performance.now` stubbing as AgentRunButton.

---

## Testability blockers

Not all of these are defects. They make the components harder to test without refactoring:

1. **Singletons with no injection point.** `useMomosStore()` and `useWebSocketClient()` are called directly inside each component. Tests need `createTestingPinia` (or equivalent) and a fake ws client that implements `hook_exists`, `add_hook` (returning `{delete}`), `remove_hook`, and `send_message`.
2. **Hook callbacks are inline closures.** Handlers are not exported. Tests must capture them via the mocked `add_hook` and invoke them directly. Extracting handlers to pure reducers would remove this dependency.
3. **Validators and sanitizers are not exported.** `isFormValid`, `updatePorts`, the duration parsers, `handleIPv4Input`, `handleIPv6Input`, and `formatHms` are closures inside `<script setup>`. They should move to a plain `.ts` module.
4. **Hold-to-finish and hold-to-close logic is duplicated and inline.** AgentRunButton and UserConsole each carry their own copy of the same rAF/timeout state machine. A shared `useHoldToConfirm` composable would make it testable once and remove the duplication.
5. **Timing sources are not injectable.** `performance.now`, `requestAnimationFrame`, and `setTimeout` are used directly. Tests must stub them explicitly.
6. **Private constants.** `ACTIVE_RUN_STATES`, `ROOT_RUN_ROLES`, `BLOCKING_RUN_STATUSES`, `COLUMNS`, and `MAX_SESSIONS` are not exported. Tests must go through the public surface, or the constants should move to a shared module.
7. **`@/api` generated functions.** Every component imports API functions directly (`getTargetAgentRun`, `startAgent`, `createKaliUser`, and others). Tests need `vi.mock("@/api")`. Result shapes (`{data, error, response}`) are assumed in several places.
8. **Global toast.** `vue3-toastify` is called statically. Mock it per test file.
9. **Translation calls in computed constants.** AgentLogs computes `ROLE_LABELS` once from `$t`, which makes it locale-unaware (see the defect list). Other components call `$t` reactively in templates.

Defects and suspected defects surfaced while reading, in order of likely impact:
- UserConsole `createNewKaliUser`: REST failure leaves `loading_dict` true, so the console shows "connecting" forever.
- TargetSettingsDialog: close-during-debounce may drop the last edit, depending on unmount ordering. The comment says "update on leave" but the code clears the timer.
- TargetSettingsDialog: invalid ports are silently dropped from the save while the input is flagged red.
- TargetSettingsDialog: the save guard checks only `getRunningTarget`, not `paused` or `interrupted`, so a paused run's `task_duration` can be overwritten.
- AgentRunButton and AgentLogs: `onMounted` registers WS hooks, but `onUnmounted` does not remove them, and the `{delete}` handle is discarded. Because `hook_exists` uses reference equality, each remount adds another handler. UserConsole does this correctly.
- AgentRunButton `loadRun`: the REST result can overwrite newer WS state (`run` and `pendingInterrupts`) if it resolves after a push.
- AgentLogs: `loadLogs` snapshot replace races with live `AgentMessage` pushes, which can drop or duplicate lines.
- AgentLogs: the `activeTargetId` watcher's REST tree response can overwrite state after a target switch.
- AgentLogs: `ROLE_LABELS` and `RUN_ROLE_LABELS` do not update on locale change.
- UserConsole `ensureTrackSession`: no in-flight guard, so duplicate session creates are possible.
- UserConsole `sendCommand`: no timeout on the pending lock; a lost reply locks the input.
- AgentRunButton `handleStart`: no fallback if the confirming WS message never arrives; the build spinner stays on.
- AttackVectors `isDataDriven`: a transient `undefined` from a caller silently switches to the live store board.
- AgentRunButton `formatHms`: renders `NaN:NaN:NaN` when `remaining_seconds` is missing.
