# Crawler report: `dashboard/src/components/ProjectSettingsPage/*`

Read in full: `ModelPickerDialog.vue` (131 lines), `ProjectSettingsPage.vue` (940 lines), `ToolsPickerDialog.vue` (108 lines). Items marked "verify" depend on code outside this directory (store, api, AISettings) that was not read.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/ProjectSettingsPage/ToolsPickerDialog.vue

- **Toggle from defaults (null/undefined `enabledTools`)** - Toggling `hydra` (default on) should yield the default set minus `hydra`. Toggling `metasploit` (default off) should yield the defaults plus `metasploit`. Tier: pure logic (extract `toggle` into a function taking `(current, groupId, groups)`). WHY: the null-means-defaults convention is the only thing keeping an unsaved project from silently disagreeing with the backend. A regression that writes `[]` or all ids here would change what gets installed/bound.
- **Explicit empty array vs null** - `[]` must render every box unchecked, and unchecking the last tool must persist `[]`, not `null`. Tier: pure logic. WHY: `null` reverts to defaults on the next load, so a user who disabled everything would have tools re-enabled after reload.
- **`isChecked` with `undefined`** - Must behave like `null` (the prop comes from an optional API field). Tier: pure logic. WHY: a `=== null` check instead of `== null` would render every box unchecked for a project without the field.
- **Add/remove on an explicit list** - Starting from `['ssh']`, toggling `ftp` gives `['ssh','ftp']`; toggling `ssh` gives `[]`. Order is not significant. Tier: pure logic. WHY: basic correctness, but the important edge is that removal does not mutate the input array (the parent's `project_settings.enabled_tools` is mutated through the model).
- **Default parity with the backend (contract test)** - Each `defaultEnabled` and the set of ids must match `backend/src/core/tool_groups.py`. Parse that file (or a shared JSON fixture) and compare. Tier: pure logic with a cross-language fixture. WHY: the file's own comment admits the two lists are hand-synced; drift silently breaks the "unset = checked" assumption. This is not a tautology because it compares against the backend source of truth.
- **i18n key resolution** - Every `labelKey` and `descKey` must resolve as `settings.tool_groups.<key>` in every locale. Tier: pure logic against the locale JSON. WHY: a missing key renders a raw key string in a dialog nobody else tests.
- **Checkbox rendering and emit (component)** - Mount with `enabledTools=null`, click a checkbox, and assert the emitted `update:enabledTools` payload. Assert the `id`/`for` pairing so clicking the label toggles the input. Tier: component (needs Dialog stub, no store).
- **Dialog visibility (component)** - Closed when `visible=false`, and the row list is absent. Low value; include only as a smoke test.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/ProjectSettingsPage/ModelPickerDialog.vue

- **Installed model selection** - When `aiModelsManager.isInstalled(name)` is true, selecting emits `select` with the model, closes the picker, and shows no confirm dialog and no download call. Tier: component (mock `aiModelsManager` and `useMomosStore`). WHY: the most common path; a regression that always prompts for download would break every model pick.
- **Not-installed confirm flow** - Selecting an uninstalled model opens the confirm dialog with the model name. "No" (`cancelDownload`) clears `pendingModel`, emits nothing, and leaves the picker open so the user can pick another model. Tier: component. WHY: a cancel that closes the picker or emits `select` would set a model the user declined.
- **Confirm calls `downloadModel` once** - "Yes" calls `store.downloadModel(name)` exactly once and closes the picker before awaiting it. Tier: component. WHY: the picker closing first is intentional, but it means a failed download still closes the picker (see next item).
- **Already-queued model skips re-download** - If `download_queue` already contains the model name, `downloadModel` must not be called again, but the "downloading" toast still shows and the watcher is still installed. Tier: component. WHY: double-clicking or re-selecting during a download must not enqueue a duplicate.
- **Download start failure** - If `downloadModel` rejects, an error toast shows, no `select` is emitted, and the watcher is not installed. Tier: component. WHY: this is the only error path in the file and it is currently untested.
- **Completion watcher emits `select` only on the queued-to-not-queued transition** - Simulate the queue containing the model, then removing it. Assert `select` emits once, `refreshInstalledModels` is called, and the success toast fires. Tier: component (needs a reactive store fake). WHY: this is the mechanism that actually sets the project's model after a download.
- **Suspected bug: watcher treats any queue removal as success** - The watcher fires `select` and the "downloaded" toast whenever the model leaves `download_queue`, with no check that the download actually succeeded. If the store removes failed entries from the queue (verify in `store/momos_store`), a failed download would set the project's model to a model that is not installed. Test: queue removal with a failed status should not emit `select`. WHY: could persist a non-existent model name into project settings.
- **Suspected bug: watcher never fires if the queue entry is gone before it is installed** - The watcher is installed after `await downloadModel`. If the download finishes before that await resolves, `wasQueued` never becomes true and `select` is never emitted, so the project keeps its old model with no feedback. Test: `downloadModel` resolves with the queue already empty; assert whatever the intended behavior is. WHY: silent no-op on a fast download.
- **Suspected bug: watcher outlives the component** - `watch` is created inside an async handler, outside setup, so it is not bound to the component scope. If the user navigates away mid-download, it still fires `select` and calls `refreshInstalledModels` later. Test: unmount during download, then trigger the queue change, and assert no emit. WHY: emitting into a torn-down parent can write to stale settings.
- **Dialog wiring (component, shallow)** - The `title` prop reaches the picker dialog, and `selectedModelName` reaches `AISettings`. Tier: component with `AISettings` stubbed. WHY: low value on its own; the interaction tests above cover most of this.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/ProjectSettingsPage/ProjectSettingsPage.vue

### Pure-logic candidates (extract first, then test)

- **`handleMaxContextWindowBlur` / parse rule** - Blank input yields `null`. `"0"`, `"-3"`, `"abc"` leave the previous value and re-format the input. `"2500.9"` yields `2500`. Suspected bug: `"0.5"` passes `Number.isFinite && > 0`, then `Math.floor(0.5)` becomes `0`, so `max_context_window` is set to `0` even though the input has `min="1"` and the handler's own comment promises "positive". Test: `"0.5"` should be rejected or clamped to a value >= 1. WHY: the backend rejects or misbehaves on 0 and the UI would send it silently.
- **Unsanitized number inputs** - `max_concurrent_agents` uses `v-model.number` with no clamp. Clearing the field gives `""`, and `0` or negatives are sent unchanged. Test: the outgoing body should never carry an invalid value. Tier: component, or pure logic if extracted. WHY: no frontend guard exists; the backend 400 would surface only as a generic error toast.
- **Browser behavior on `type="number"`** - An invalid entry such as "abc" reports `value === ""` to v-model, and blur then clears the field to `null`. Test in a real DOM: typing garbage then blurring should not silently clear a saved value. WHY: data-loss edge.
- **`roleModelButtonLabel`** - Three branches: the role's model name if set, `models.using_base_model` if only the base is set, and `models.select_model` otherwise. An empty string must fall back (it is falsy). Tier: pure logic (pass the base name as an argument). WHY: this label is the only UI signal that a role silently inherits the base model.
- **`activePromptText` get/set mapping** - Each tab must read and write only its own `*_starting_prompt` field, and null fields must read as `""`. Tier: pure logic (extract a tab-to-field map). WHY: a swapped mapping would overwrite the wrong role's prompt, a silent data-corruption bug.
- **`activePromptPlaceholders`** - `{{attack_vector}}` appears only for the `pentesting` tab. Tier: pure logic. WHY: a regression would advertise a placeholder the backend substitutes only for pentesting.
- **`isMultiAgent`** - Only the exact string `multi_agent` enables the role fields and the `max_concurrent_agents` input. Tier: pure logic. WHY: determines which whole section renders.
- **`saveStatusText` / `saveStatusClass`** - Three states map to the correct i18n key and CSS class. Tier: pure logic or simple component. Low value; include only as a smoke test.

### Autosave and load/race logic (component, fake timers, mocked `@/api` and store)

- **Debounce coalesces edits** - Several edits within 800 ms produce exactly one `updateProjectSettings` call with the final values. Tier: component. WHY: this is the core autosave contract.
- **No save on initial load** - Loading settings must not trigger `updateProjectSettings`. The `suppressNextAutosave` flag exists for this. Tier: component. WHY: a regression would write a redundant PUT on every page open.
- **Edit after load saves exactly once** - The first real edit after a load must not be swallowed by the suppress flag. Tier: component. WHY: the flag is consumed by the first watcher callback, so any coalescing or ordering change would silently drop the first user edit.
- **Suspected bug: out-of-order project loads** - `load_settings` has no check after `await getProjectSettings` that `projectID` still equals `store.openedProject`. If project A's fetch resolves after the user switches to B, A's settings land in `project_settings` while `openedProject` is B. Subsequent edits then autosave A's body under B's id (the save captures `store.openedProject` at edit time). Test: resolve the A fetch after B, then edit, and assert the request targets A's data under A's id. WHY: cross-project data corruption. This is the highest-value test in this file.
- **Project switch mid-debounce** - Edit A, switch to B within 800 ms; A's save still fires with A's id and A's snapshot, and B's load does not cancel it. Tier: component. WHY: the per-project map exists specifically for this.
- **Unmount flushes pending saves** - Edit, then unmount before the timer; `updateProjectSettings` should fire immediately with the latest values. Tier: component. WHY: the tool-switch path would otherwise drop the last edit.
- **Suspected bug: delete with a pending autosave** - `confirmDeleteProject` does not clear `pendingAutosaves` for the deleted project. If an edit is pending during delete, the timer fires a save against a deleted id and shows an error toast. Test: delete with a pending timer; assert no save is sent (verify `store.deleteProject` behavior first). WHY: spurious error toast and a 404 against a removed project.
- **Save failure paths** - `result.error` and a thrown exception both set status to `error`, show the toast, and a subsequent successful edit resets status to `saved`. Tier: component. WHY: the only feedback channel for failed saves, and the status is teleported out of the component.
- **Single shared `saveStatus`** - Saving A while switching to B shows B's status; a late A response can overwrite it. Low severity; test once the intended behavior is decided.

### Dirty state and cancel

- There is no dirty-state tracking, no Save button, and no discard/cancel path; everything is autosave. Tests should therefore assert that no request is sent without an edit. A gap to note: there is no `beforeunload` handler, so a pending 800 ms autosave is lost on tab close or reload. This is a product decision, not a testable regression today.

### Conditional rendering (component)

- **Whole page gated on `project_settings !== null`** - With a null fetch result, no wrapper, teleport, dialogs, or pickers render, and no error is thrown. WHY: a fetch failure must not crash the page.
- **Role rows hidden outside multi_agent** - Orchestrator, scouting, pentesting, and reporting rows and `max_concurrent_agents` disappear for any non-`multi_agent` mode. The prompt dialog shows the single `starting_prompt` editor in that mode and the 4-tab editor in multi-agent mode. Dialog title switches with it. WHY: wrong mode gating shows the wrong fields and writes the wrong prompt field.
- **Clear (✕) buttons** - Visible only when the role model is set; clicking sets the field to `''` (not `null`) and hides the button. WHY: `''` is the backend's "fall back to base" signal, so `null` vs `''` matters.
- **`isScanRunning` disables the model and tool controls** - Asserts disabled on the model buttons, tools button, max-context input, `max_concurrent_agents`, and ✕ buttons while a scan runs.
- **Suspected gaps in scan gating** - The delete button is gated only by `isDeleting`, not `isScanRunning`, so a project can be deleted mid-scan. The checkboxes, the prompt-editor button, and the prompt editor itself are not gated. Decide intent, then test. WHY: deleting a project under a live scan is a plausible data-loss path.

### allow_shell / allow_install_packages coupling (component)

- **Turning shell off unchecks install** - `onAllowShellChanged` sets `allow_install_packages=false` when `allow_shell` becomes false. Tier: component (real DOM, so the test exercises the actual listener order: the `v-model` listener must run before `@change`). WHY: mirrors the backend 400 rule; without it saves fail.
- **Turning shell on does not auto-check install** - Asserts `allow_install_packages` is unchanged. WHY: prevents an over-eager handler from silently enabling a privileged setting.
- **Inconsistent loaded state** - Loading `allow_shell=false, allow_install_packages=true` shows install checked but disabled. Asserts the chosen behavior (whether the UI corrects it or leaves it). WHY: the backend returns this state from older data; the UI should not send the 400 on the next autosave.

### Model picker wiring (component)

- **Each picker writes its own field** - Six picker dialogs are wired to six handlers. Open each picker, select a model, and assert only the matching field changes (base, parsing, orchestrator, scouting, pentesting, reporting). Tier: component with `ModelPickerDialog` stubbed to emit `select`. WHY: a copy-paste miswiring (for example, parsing writing to base) is easy to introduce with six near-identical handlers and no current test.
- **Picker selection of an uninstalled model** - The field is set only after the picker emits `select` (after download completes), not when the picker closes. WHY: confirms the deferred-assignment behavior the picker depends on.

### Teardown and deletion

- **Delete success** - `store.deleteProject` is called, the dialog closes, a success toast shows, and `load_settings('')` nulls the settings and hides the page. Tier: component.
- **Delete failure** - Error toast, dialog stays open, `isDeleting` returns to false. Tier: component.

## Testability blockers

1. **Logic lives inline in `<script setup>`, not exported.** `handleMaxContextWindowBlur`, `roleModelButtonLabel`, the `activePromptText` mapping, `onAllowShellChanged`, and the autosave/debounce machinery cannot be imported. Extract them into a composable (for example `useProjectSettingsAutosave`) and pure helpers (`parseMaxContextWindow`, `roleModelButtonLabel`, a tab-to-field map) before writing unit tests. Mounting the whole SFC for each of these is slow and fragile.
2. **Module-level singletons need mocks.** `aiModelsManager` (from `@/components/tools`) and `useMomosStore` are imported directly, not injected. Tests must mock them, which is brittle for the download watcher and the running-target getter. Injecting them (or accepting them as composable args) would fix this.
3. **Watcher created outside setup in `ModelPickerDialog`.** The completion `watch` is installed inside an async handler, so it is not scoped to the component. Tests cannot verify teardown on unmount without restructuring it (for example, a `watch` installed in setup with an explicit download-tracking ref).
4. **Timing-dependent `suppressNextAutosave` flag.** Correctness depends on the deep watcher's flush order. Tests need `flushPromises`/`nextTick` plus fake timers, and the flag itself should be replaced by a comparison against the loaded object or a load-token to make the behavior explicit.
5. **Teleport target `#context-header-extra`.** Component tests must create that element in `document.body` first, or the teleport warns and renders nothing.
6. **`md-editor-v3` and `@/assets/md-editor.css`.** `MdEditor` is heavy and the CSS import needs a Vitest alias or stub. Stub `MdEditor` with a textarea that emits `update:modelValue`.
7. **Cross-language duplication in `ToolsPickerDialog.vue`.** `TOOL_GROUPS` is hand-mirrored from `backend/src/core/tool_groups.py`. The parity test needs to read that Python file (or a generated JSON fixture). Without that, drift is untestable.
8. **Child components not in scope.** `Dialog`, `Tooltip`, and `AISettings` (its `selectable`/`select` contract is implicit) must be stubbed or separately covered; `AISettings` in particular is needed to test the picker's real selection behavior.
9. **Store and API contracts not in scope.** `store.downloadModel`, `store.download_queue` (does it remove failed entries?), `store.deleteProject`, and `store.getRunningTarget` determine several suspected-bug tests. These should be verified against `store/momos_store` before the tests are written.
10. **No `beforeunload` handling.** A pending autosave on tab close is untestable as written and is lost; this is a design gap rather than a test blocker.
