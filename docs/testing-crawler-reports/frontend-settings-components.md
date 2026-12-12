# Crawler report: `dashboard/src/components/Settings/*`

All three files read in full: AIBox.vue (320 lines), AISettings.vue (177), SettingsDialog.vue (43). For context the module they depend on, `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/tools.ts` (AIModelsManager singleton, USER_SETTINGS_KEYS, user_settings), was also read. The store (`useMomosStore`, `downloadModel`, `download_queue`, `getQueueObjectCompletion`), `Dialog.vue`, and the `@/api` client were not inspected here, so claims that depend on them are marked "verify".

Headline: nothing in this folder performs a save or form validation. The "settings" are model install, delete, and select actions. There is no API key or text field with validation, so there is no failed-save or partially-filled-form path to test here. The testable surface is download/delete state transitions, list derivation, and tab switching.

---

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/Settings/AIBox.vue

Single model card. Props: `model`, `installed`, `selected`. Emits: `deleted`, `download-finished`, `select`.

- **Install click when not installed calls `store.downloadModel(model.name)` and nothing else.** Test: with `installed=false`, clicking the install button calls the store action with the model name and does not set `toDelete`. Tier: component (mock store). Why: catches a regression where install and delete get swapped by the `installed ? ... : ...` ternary, which would delete a model the user meant to download.
- **Delete flow is two-step.** Test: with `installed=true`, clicking the button opens the confirm Dialog and does not call `deleteModel`. Clicking "yes" calls `deleteModel` with `{ body: { model_name } }`. Clicking "no" closes the dialog without calling the API. Tier: component. Why: guards against accidental deletion of multi-GB models.
- **Success path emits `deleted` only on HTTP 200.** Test: mock `deleteModel` to resolve `{ response: { status: 200 } }` and assert the `deleted` emit and success toast. Tier: component. Why: this is the only trigger for the parent to refresh the installed list.
- **Failure path is silent (bug candidate).** `_deleteModel` only handles `status === 200`. For any other status, or a missing `response` (a network error), there is no toast, no error message, and no emit. Test: mock `deleteModel` to resolve `{ error: ..., response: { status: 500 } }`, and assert the user sees an error toast and the card stays installed. Expected to fail today. Tier: component. Why: the user gets no feedback that the delete did not happen.
- **Race: dialog closes before the delete completes.** The "yes" handler calls `_deleteModel()` without `await`, then sets `toDelete = false` immediately. Test: with a pending `deleteModel` promise, assert the dialog closes but the `deleted` emit has not fired yet, then assert it fires on resolve. Tier: component. Why: if someone later assumes the close means completion, they will get a stale card.
- **Confirm-dialog clicks may bubble to the card's select handler (verify).** The root `div` has `@click="emits('select')"`. Only the install/delete button uses `.stop`. The Yes/No buttons inside the Dialog do not. If `Dialog.vue` does not teleport, clicking "No" also emits `select`. Test: click "No" and assert `select` is not emitted. Tier: component. Check `Dialog.vue` first to confirm whether it teleports.
- **`isBeingDownloaded()` hides the action button and drives progress.** Test: when `store.download_queue` contains this model name, the action button is not rendered and a `<progress>` is rendered with `value`/`max` from `getQueueObjectCompletion`. Tier: component. Why: prevents double-download and shows progress.
- **`download-finished` fires on the true-to-false transition only.** Test: flip the queue from containing the model to not containing it, and assert one `download-finished` emit. Also assert no emit when the model was never queued. Tier: component. Why: `AISettings` relies on this to refresh the installed list. A regression that emits on every queue change causes spurious refetches.
- **A failed download still emits `download-finished` (design question).** The watcher cannot distinguish success from failure because it only sees the queue leave. If `downloadModel` fails and removes the queue item, the card returns to the install state with no error shown. Test: assert the card shows an error state (currently not implemented). Tier: component, plus a store mock. Why: a user clicks install, nothing happens, and they have no reason to believe it failed.
- **`store.downloadModel` return value and rejection are not handled.** The inline async handler does `await store.downloadModel(...)` with no try/catch. Test: when the store action rejects, assert no unhandled rejection and some user-visible error. Tier: component. Why: an unhandled rejection in the click handler is easy to miss.
- **Label formatting edge cases (pure logic candidates).** The card renders `parameters_size_b.toFixed(1)`, `size_gb.toFixed(1)`, and `context_window / 1000` with a literal "K". Examples: `context_window = 131072` renders as `131.072K`. If `parameters_size_b` or `size_gb` is null or undefined, `toFixed` throws and the whole card crashes. Test: extract the formatters into a pure function and cover integer, fractional, and missing values. In the component, assert the card still renders when a numeric field is null. Tier: pure logic for the formatters, component for the crash. Why: a single malformed model entry from the API should not take down the whole model list.
- **Thinking badge is conditional on `model.thinking`.** Test: the psychology icon and the "thinking" expanded label both appear only when `thinking` is true. Tier: component. Why: a low-value check, but cheap, and catches a flipped condition.
- **`selected` only changes styling.** Test: `is-selected` class is applied when `selected` is true. Tier: component. Low priority.

Not worth testing: hover-driven CSS transitions and `max-height`. jsdom cannot assert them meaningfully. Test the presence of the action button and its aria-label instead.

---

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/Settings/AISettings.vue

Lists installed models, recommended agent and parsing models, and all downloadable models grouped by family. Uses the singleton `aiModelsManager` from `../tools`. Prop `selectable` gates `select` emits.

- **Search input is inert (gap).** `<input class="input-field border" />` has no `v-model` and no `@input`, so typing filters nothing. Test (to write once the feature exists): typing "llama" hides non-matching cards. Today the test would assert that filtering happens, and it fails. Tier: component. Flag this to the team; do not write a test that just asserts the input exists.
- **Installed section appears only when there are installed models.** Test: with `installed_models = []`, the "installed" heading is absent. With one or more, it renders each with `installed=true`. Tier: component. Why: a stale or wrong empty-state check hides the user's installed models.
- **Models appear in multiple sections (possible duplication bug).** `getModelsByFamily()` iterates the full `downloadable_models`, including models that are also in the recommended lists. A recommended model therefore renders in the Recommended section and again in its family section. Test: given one model with `recommended='agent'` and `family='X'`, assert it renders once per intended section and decide whether two is correct. Tier: component. Why: duplicate cards with the same key in one view confuse users and make selection ambiguous in picker mode.
- **Sorting happens in the template on freshly filtered arrays.** `getRecommendedAgentModels().sort(...)` and `models.sort(...)` sort new arrays, so the store is not mutated. Test: after render, `downloadable_models.value` order is unchanged. Tier: component. Why: a future refactor to pre-sorted store state or to `.sort()` on a shared array would reorder the source data for every consumer, including `ProjectDialog.vue` and `ModelPickerDialog.vue`.
- **Ascending sort by parameter size.** Test: with mixed sizes, the rendered order is ascending by `parameters_size_b`. Tier: pure logic if you extract the comparator, otherwise component. Low-medium priority.
- **`isSelected` requires `selectable`.** Test: with `selectable=false`, no card has `is-selected` even when `selectedModelName` matches. With `selectable=true` and a matching name, exactly that card is selected. Tier: component. Why: prevents a selection highlight in the read-only settings view.
- **`onSelect` emits only when `selectable`.** Test: with `selectable=false`, clicking a card emits nothing. With `selectable=true`, it emits `select` with the full model object. Tier: component. Why: the Settings dialog does not pass `selectable`, so this is a guard against accidental selection there.
- **`refreshInstalledModels` runs on `deleted` and `download-finished`.** Test: emitting `deleted` from a child triggers `aiModelsManager.refreshInstalledModels` once. Tier: component, mock the manager. Why: removing this wiring leaves the installed list stale after a delete.
- **Mount triggers `initialize()`, which fetches downloadable and installed lists.** Test: on mount, both refreshes run, in order. Tier: component, mock the manager. Why: a missing initialize leaves the view empty on first open.
- **Empty state when the API fails (gap).** `initialize()` swallows errors and leaves lists empty, so the view shows no cards and no message. Test: with the manager reporting an error, assert the user sees an error or empty-state message. Expected to fail today. Tier: component. Why: an empty catalog is indistinguishable from a broken backend.

---

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/Settings/SettingsDialog.vue

Wraps a `Dialog` with a left tab column built from `user_settings` and a right pane that renders `AISettings` only when the AI tab is selected.

- **Default tab is the first entry in `user_settings`.** Test: on open, the AI tab is active and `AISettings` is rendered. Tier: component. Why: `user_settings[0]?.key ?? ''` falls back to `''` if the list is empty. A test for that empty fallback would just check the `??` operator, so skip it.
- **Clicking a tab updates the active state.** Test: clicking the user-options tab adds `is-active` to it and removes it from the AI tab. Tier: component. Why: basic navigation.
- **User-options tab renders an empty pane (gap).** There is no `v-if` branch for `USER_SETTINGS_KEYS.USER_OPTIONS`, so selecting that tab shows an empty right column. Test: selecting the user-options tab renders no content and does not crash. Flag the empty pane as unfinished. Tier: component. Why: an intentional placeholder should be documented, not discovered by users.
- **`v-model` (`showSettings`) propagates visibility.** Test: the dialog is visible when the parent binds `true`, and closing it emits `update:modelValue` with `false`. Tier: component. Why: this is the only way the parent knows the dialog closed. Note that the `Dialog` binding is `v-model:visible` and the outer binding is `defineModel`. Verify the names match the `Dialog` contract.
- **Tab selection persists across reopen (design question).** `selectedSettings` is a local ref, so reopening keeps the last tab only if the component stays mounted. Test: decide the intended behavior, then assert it. Tier: component. Low priority.

---

## Testability blockers

1. **Singleton manager with no reset.** `AIModelsManager` uses a private static `instance` and `getInstance()`, with no reset method. Tests that mutate `installed_models` or `downloadable_models` leak state between cases. Workaround: mock `../tools` per test with `vi.mock`, or reset `.value` in `beforeEach`. A small `resetForTests()` would be cleaner.
2. **Real API calls on mount.** `AISettings.onMounted` calls `initialize()`, which calls `getDownloadableModels` and `getModelsList` from the generated client. Every test must mock `@/api` or the manager, or it will attempt network calls.
3. **`AIBox` imports `deleteModel` directly from `@/api`, not through the store.** The success path depends on the response shape `{ response: { status } }`. Mocks must reproduce that shape exactly, or the success and failure branches cannot be distinguished.
4. **Store coupling.** `AIBox` reads `store.download_queue`, `store.getQueueObjectCompletion`, and `store.downloadModel`. Use `createTestingPinia` with stubbed actions, and document the expected queue item shape (`model_name`, `completed`, `total`).
5. **Toast and i18n globals.** `vue3-toastify` is a static import with `toast.POSITION`, so the module needs a mock. `$t` comes from `useI18n`, so tests either mock `vue-i18n` to return keys or install the real plugin with the locale. Without this, aria-label assertions are fragile.
6. **No `data-testid` hooks.** Selectors rely on classes such as `.action-button` and `.model-meta`, or on aria-labels that change with translations. Adding `data-testid` to the action button, the card root, and each list section would make component tests much more stable.
7. **Dialog teleport behavior unknown.** Whether `Dialog.vue` teleports determines whether the confirm-button bubbling test is valid. Inspect `Dialog.vue` before writing it.
8. **`toFixed` on possibly null numeric fields.** Not a blocker for mounting, but tests must provide numeric fields or the card crashes. Decide whether the API contract guarantees them.
9. **Hover-only action visibility.** The action button is `opacity: 0` and `pointer-events: none` until hover. Tests should query the element and its aria-label, not visibility, because jsdom does not apply the hover CSS.
