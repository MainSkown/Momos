# Crawler report: `dashboard/src/components/MainPage/*`, `MainPage.vue`, `App.vue`, `AppHeader.vue`

All 8 in-scope files read in full: `MainPage.vue`, `App.vue`, `AppHeader.vue`, and the four files in `MainPage/`. To check claims that depend on them, `store/momos_store.ts`, `websockets/websocket_client.ts`, and `components/tools.ts` were also grepped. `Dialog.vue`, `AIBox.vue`, `SettingsDialog.vue`, and the child pages were not read; anything that depends on them is marked as unverified.

---

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/MainPage.vue

Tiers: component (mount + mocked Pinia store, child pages stubbed).

- **Project-less state gating.** With `store.getProjects` empty, `ToolsBar` and `ContextView` must not render, while `ProjectBar` still shows its empty-state CTA. Changing `projects` from `[]` to one project should mount the tools layout.
  - Why: this is the first-run path. A regression here either hides the create-project entry point or renders tool pages with no project behind them.
- **Tool switching drives the visible page.** Using the `ToolsBar` v-model, each `TOOLS_KEYS` value should render exactly one of Overview, Vulnerabilities, HistoryPage, or ProjectSettingsPage. Stub the child pages and assert on which stub is present.
  - Why: the `v-if` chain has no fallback. A mismatched key or a renamed constant leaves the content area blank with no error.
- **Context title follows the current tool, with a fallback.** `currentToolLabel` should return the translated name for a known key and `context_window.context_window` for an unknown or empty key.
  - Why: the fallback is the only guard against an empty header when `tools` changes or `tools[0]` is undefined. Pure logic if extracted; otherwise assert the rendered title.
- **Initial tool is `tools[0]`.** On mount the default page should be the first entry in `tools`.
  - Why: a reorder in `tools.ts` silently changes the landing page. Low priority.
- **Startup ordering and error isolation.** On mount, `reloadProjects()` must run before `loadQueue()`. A rejected `reloadProjects()` currently skips `loadQueue()` because both sit in one `try`.
  - Why: this is a likely real bug. A failed project fetch also leaves the download queue unloaded, even though the two calls are independent. The test should assert whichever behavior is intended, which is probably that `loadQueue` still runs. It currently does not.
- **Startup error is swallowed.** A failing `reloadProjects()` should log and not throw out of `onMounted`. The test should verify that no unhandled rejection escapes.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/App.vue

Tier: component (shallow mount). The file is a two-line composition of `AppHeader` and `MainPage`.

- **No meaningful unit tests.** Mounting it and asserting that both children render only re-tests Vue's template compiler. Cover this through the MainPage and AppHeader tests or an E2E smoke test. Do not write a dedicated unit test.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/AppHeader.vue

Tier: component (mount with `SettingsDialog` stubbed).

- **Settings button opens the dialog.** Clicking the gear button should set `showSettings` to true, which passes `true` to `SettingsDialog` through `v-model`.
  - Why: this is the only entry point to settings. A broken `v-model` binding or a changed event name leaves the dialog permanently closed.
- **Dialog close propagates back.** When the child emits a close (`update:modelValue` with `false`), the header's state should reset so the button reopens the dialog.
  - Why: a one-way binding would leave the dialog stuck open or make the second open a no-op.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/MainPage/ContextView.vue

Tier: component. The file is presentational: a `title` prop, a header row, an empty `#context-header-extra` div, and a default slot.

- **Slot content renders under the header.** Mount with a slot and assert that the content appears after the separator. Low value on its own.
- **Teleport target contract.** The `#context-header-extra` div is the mount point for child teleports (for example, an autosave indicator in ProjectSettingsPage). A test should attach the component to the document and verify the element with that id exists. If it is missing, Vue emits a teleport-target warning.
  - Why: the id is a global DOM contract that nothing enforces. If it is renamed, child teleports fail with only a console warning and no visible error.
- **Long title does not push the extra slot out of view.** This is a CSS rule (`min-width: 0`) and is only checkable in a real browser or with layout-aware E2E. Skip in unit tests.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/MainPage/ProjectBar.vue

Tiers: component for the rendering and click behavior, pure logic for the create-button gate (which lives in ProjectDialog).

- **Project chip click sets the active project.** Clicking a project button should set `store.openedProject` to that project's id, and that button alone should get `is-active`.
  - Why: this is the core project-switching state transition. Downstream, ToolsBar's watcher reloads settings and Kali status keyed on this id.
- **Empty-state CTA appears only when there are no projects.** The "no projects" block should show when `store.projects.length === 0` and disappear once one project exists. Its button should open the dialog.
  - Why: this is the entry point for first-run users.
- **Setup-time auto-select is a no-op on fresh load.** The `if (store.openedProject === "")` block runs during setup, before `reloadProjects()` resolves. The store action itself already selects the first project (`momos_store.ts` lines 234-235 and 259-260), so this block only matters when projects already exist at mount. Test that a pre-populated store with `openedProject === ""` gets the first id, but do not treat this as the main selection mechanism.
- **Deleting the active project falls back.** The store's delete action reassigns `openedProject` to the first remaining project (lines 275-276). A component test should verify that the bar reflects the new active chip after the store changes. This is a store-level behavior, so a store test is the better home, but a bar-level assertion catches a broken reactive link.
- **Dialog opens from both the "+" button and the empty-state CTA.** Both should set the dialog's `show_add_project` to true.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/MainPage/ProjectDialog.vue

This file has the create-project validation, split between a computed gate and a re-validating handler.

Tiers: pure logic for `canCreateProject` and the name-trimming rule (once extracted, or tested through the rendered `disabled` attribute). Component for the remaining flow.

- **Whitespace-only name blocks creation.** `"   "` should leave `canCreateProject` false and the Add button disabled. A name with surrounding spaces should be sent to `store.addProject` trimmed.
  - Why: `trim()` is applied in two places (the gate and the submit). If one is removed, whitespace-padded names get saved.
- **Both models must be selected and installed.** `canCreateProject` requires a non-empty agent and parsing selection and `isInstalled` for each. Test these cases: name set but no models, only one model selected, selected but not installed. Each should keep the button disabled.
  - Why: this is the main validation, and the four boolean terms each need a distinct case.
- **Selecting a not-installed model keeps Add disabled.** An `AIBox` `select` event for a model with `installed === false` should not enable the button. This is the path a user takes when they pick a recommended model they have not downloaded yet.
  - Why: a regression here sends a project creation request with a model that does not exist locally.
- **Deleting the selected model disables creation.** After `AIBox` emits `deleted` for the selected agent or parsing model, `refreshInstalledModels` runs and the selection is no longer installed, so the button should disable. The selection itself is not cleared.
  - Why: the stale selection is intentional or accidental, and the test documents which. If the user re-downloads the model, creation re-enables without re-selecting, which may be surprising.
- **Same model can fill both roles.** Nothing prevents selecting one model as both the agent and the parsing model. Write a test that documents the intended behavior. This is a product question as much as a bug.
- **Dialog submit resets state only on success.** When `store.addProject` resolves, the name, both selections, both expand toggles, and `show_add_project` should reset. When it rejects, the toast should fire and the form should keep its values.
  - Why: a failed create must not wipe the user's input, and a successful one must not leave stale values for the next open.
- **Cancel does not reset the form.** `ProjectBar` keeps `ProjectDialog` mounted, so typed values and selections persist across close and reopen unless `Dialog.vue` unmounts its body. Verify whichever behavior is intended. This depends on `Dialog.vue`, which was not read.
- **Toast error mapping.** The four `notify.*` keys map to four distinct failures. Only the `addProject` rejection branch is reachable through the UI, because the button is disabled whenever the other guards would trip. Testing the individual guard toasts by calling `add_Project` directly would test unreachable code. Prefer asserting that `store.addProject` is never called when the button is disabled.
- **Installed models listed under "show installed".** `extraInstalledAgentModels` and `extraInstalledParsingModels` should contain only installed models that are not in the recommended list. Test with one recommended-and-installed model, one extra-installed model, and one not-installed model. The extra-installed lists should contain exactly the extra one.
  - Why: the set-difference logic has no test coverage today and is easy to invert.
- **Sorting by `parameters_size_b`.** The template sorts the recommended lists ascending by size inline. `getRecommendedAgentModels()` returns a fresh array from `.filter()` (in `tools.ts`), so the in-place `.sort()` does not mutate shared state. Test ordering, not mutation.
- **`aiModelsManager.initialize()` on mount.** Mounting should call `initialize()` once. It is not guarded, so remounting triggers two network loads.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/MainPage/ToolsBar.vue

This file has the most logic in the scope. Most of it is in functions local to `<script setup>` and not exported, which is a testability problem (see the blockers below).

Tiers: pure logic for the download and formatting helpers. Component for the tool buttons and the Kali status behavior.

- **Download time estimate (`calculateEstimatedDownloadTime`).** Pure logic. Cases:
  - `completed === 0` returns 0.
  - `completed >= total` returns 0.
  - `elapsed <= 0` returns 0, which prevents a divide-by-zero on the first tick.
  - A normal case: remaining time equals `remaining_bytes / (completed / elapsed)`, rounded and clamped at 0.
  - Why: the first progress event often has `completed === 0` or near-zero elapsed time, and a bug there shows `Infinity` or `NaN` in the UI.
- **Time formatting (`formatMsToHoursMinutes`).** Pure logic, with i18n mocked to echo keys and params. Cases:
  - `0`, negative, and `undefined`-like inputs return the zero label.
  - Under one minute returns `"Ns"`, not the hours/minutes format. Test this boundary at 59_999 ms and 60_000 ms.
  - Minutes are zero-padded and hours are not. Test 61 minutes and 125 minutes.
  - Why: the sub-minute format is a deliberate UX choice that differs from the other branch, which makes it easy to break in a refactor.
- **GB conversion (`toGBHelper`).** Pure logic. Cases: `0` gives `"0.0"`, `1024**3` gives `"1.0"`, and a fractional value rounds to one decimal. Low value on its own; combine with the progress-text rendering.
- **Queue shows only the head item.** `getFirstInDownloadQueue()` always returns index 0. If two downloads are queued, the second is invisible and nothing indicates it. Write a test that documents this, and consider whether it is intentional.
- **Done state swaps the progress text for an icon.** The GB counter is hidden when `status` is `'done'` or `'success'`, and a `task_alt` icon is shown instead. Test both status values and one non-matching value such as `'downloading'`. The comparison is case-sensitive, so `'Done'` would show the counter.
- **Queue row hidden when the queue is empty.** With `download_queue` empty, the entire download block should not render.
- **Tool buttons emit the key.** Clicking a tool should set the `v-model` to that tool's key and mark only that button `is-active`.
- **Project config summary falls back to "none selected".** When `project_settings` is null, or its model names are empty, both rows should show the `models.none_selected` label. The `title` attribute should be `undefined` in that case, not the empty string.
- **Summary reflects store updates without a reload.** `project_settings` reads from `store.getProjectSettings`, so changing the stored settings should update the rows immediately. This is the point of the in-file comment, and it is worth a test because the comment is the only thing describing it.
- **Kali status mapping.** `loadKaliStatus` maps `building` to pending, `active` to active, anything else to inactive, and a missing result to inactive. Test each branch with a mocked `getProjectKaliStatus`.
- **Kali status for a switched project (likely bug).** `loadKaliStatus` does not check that the response's project id matches `store.openedProject` before writing `kaliStatus`. If the user switches from project A to B while A's request is in flight, A's status is written after B's watcher has run. Write a test with two controllable promises that resolve out of order and assert that the final status matches project B.
  - Why: this is a real race with a visible symptom (wrong Kali indicator for the active project).
- **Kali status does not reset on switch.** The watcher calls `loadKaliStatus` but does not reset `kaliStatus` to `inactive` first, so the previous project's status shows until the response arrives. Test that the indicator is cleared or pending during the fetch, depending on the intended behavior.
- **WebSocket updates respect the active project.** `KaliContainerActive` and `KaliCreationStage` handlers ignore messages for other project ids and messages with `error` set. Test each: a matching id updates status, a non-matching id is ignored, and an error message is ignored.
  - Why: a missing project-id check here makes one project's container start light up another project's indicator.
- **Unhandled rejections on fetch failure.** `loadProjectSettings` and `loadKaliStatus` are called without `await` or `catch` in `onMounted` and the watcher. If the API call throws (not just returns an error object), the rejection is unhandled. Test with a rejecting mock and assert the expected behavior: a caught error and a stable state, not an uncaught rejection.
- **Listener leak on remount (likely bug).** `onMounted` adds two hooks guarded by `hook_exists`. That check compares callback identity, and the callbacks are created inside `setup`, so a remount creates new functions and the guard is always false. There is no `onUnmounted` that calls `remove_hook`. `ToolsBar` is rendered only when projects exist, so going from zero projects to one and back accumulates hooks. Test by mounting, unmounting, and remounting, then asserting the hook list has one entry per type.
  - Why: hooks are never removed and each remount leaks a stale closure that still writes to `kaliStatus`.
- **Unused binding.** `remaining` is returned from `getDownloadTimeStats` but never rendered. Dead code, not a test target.

---

## Testability blockers

1. **ToolsBar helpers are not exported.** `calculateEstimatedDownloadTime`, `formatMsToHoursMinutes`, `toGBHelper`, and `getDownloadTimeStats` live inside `<script setup>`. The most valuable logic in the scope cannot be unit-tested without extracting it to a module such as `utils/downloadProgress.ts`. That extraction is needed before the pure-logic cases above can be written.
2. **ToolsBar uses the WebSocket singleton.** `useWebSocketClient()` returns a shared instance, and `hook_exists` / `add_hook` mutate it. Tests need either a mock of `@/websockets/websocket_client` or a way to inject a client, and must clear hooks between tests to avoid cross-test leakage.
3. **ProjectDialog uses the `aiModelsManager` singleton.** It is imported from `tools.ts` and `initialize()` runs in `onMounted` and triggers API calls. The test needs to mock the module, and the mock must return controllable `installed_models` as a `Ref`, because `isInstalled` and both `extra*` computeds read it reactively.
4. **`vue3-toastify` is a global side effect.** Tests need to mock `toast` and assert on the calls, not on rendered toast DOM.
5. **Shared Pinia state across components.** `openedProject`, `projects`, and `download_queue` are global. Each test must reset the store (for example, `createTestingPinia` with a fresh instance per test), or ProjectBar's setup-time auto-select and ToolsBar's watcher will leak between tests.
6. **Real store actions call the API.** `reloadProjects`, `addProject`, and `loadQueue` make network calls. The tests should stub the store actions or mock the API module. Using the real actions makes the startup-ordering test in MainPage.vue depend on network timing.
7. **i18n.** Every `$t` call needs a mock that returns the key (and interpolates params where the time-format tests need it). Assertions on translated strings would otherwise depend on locale files.
8. **MainPage.vue mounts heavy child pages.** `Overview`, `Vulnerabilities`, `HistoryPage`, and `ProjectSettingsPage` must be stubbed, or tool-switching tests will pull in their own stores and APIs.
9. **ContextView teleport target.** Child teleports need `#context-header-extra` present in the document. Mount with `attachTo: document.body`, or the teleport will warn and fail silently.
10. **Unread dependencies.** `Dialog.vue` (controls whether ProjectDialog's form state survives close), `AIBox.vue` (emits `select`, `download-finished`, `deleted`), and `SettingsDialog.vue` were not read. The ProjectDialog and AppHeader tests depend on their event contracts, and those should be confirmed before writing tests.
