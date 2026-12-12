# Crawler report: `dashboard/src/components/Vulnerabilities/*`

## Scope note
Read all three files in full: Vulnerabilities.vue (174 lines), VulnerabilityCard.vue (199), VulnerabilityEditDialog.vue (207). Two small cross-checks outside the directory, for context only: `src/types.ts` (SEVERITY_LEVELS, tVulnerability) and `src/assets/main.css` (severity-* classes). Dialog.vue, Tooltip.vue, the `@/api` functions, and the Pinia store were not read.

Key facts found while reading:
- Severity is never computed client-side. The card shows `vulnerability.severity` from the server and colors it via the global `.severity-{level}` classes in main.css (critical/high/medium/low/informational). Nothing maps a score to a severity.
- The edit dialog's severity radios are all `disabled`, so the severity can't be changed here. The tooltip says it is "locked by vector", but the vector is editable and the save body never sends severity or score.
- types.ts says SEVERITY_LEVELS "drives ... the severity filter dropdown". Vulnerabilities.vue has no severity filter, so that comment is stale or the filter is missing.

---

## Vulnerabilities.vue

Filter/sort logic is an inline `computed` (`filteredVulnerabilities`, lines 110-134) plus `distinctModels` (102-108). It is not exported, so it can only be exercised by mounting the component.

- **Name filter is case-insensitive substring.** Test "ABC" matches "xabcx", and empty string matches all. Tier: component (or pure logic if extracted). Catches regressions where `toLowerCase` is dropped from one side.
- **Target filter is by id, not name.** Test that `found_in` must equal the selected target id, and that an empty target value means no filter. Catches a switch to name comparison, which breaks when two targets share a name.
- **Model filter is exact match.** Test that "gpt-4" does not match "gpt-4o". Catches an accidental `includes` on model.
- **Date range uses `created_at.slice(0, 10)` string comparison.** Test inclusive boundaries (from === created date, to === created date), from > to (empty result), and `created_at` values near midnight. The code comment admits timezone issues, so the test should pin the current behavior rather than assert a timezone-correct result. Tier: pure logic if extracted.
- **Sort is by `created_at` descending through `new Date().getTime()`.** Test mixed timezone offsets (`+02:00` vs `Z`). The sort uses real time, but the date filter uses the string prefix, so the two can disagree. Also test that identical timestamps are stable and that the source array is not mutated (`.filter` copies first, so this should hold).
- **`distinctModels`** should dedupe, skip null/empty `found_by_model`, and sort. Test a null model is excluded from the dropdown but its vulnerabilities still show when no model filter is set.
- **Stale filters across project switch.** `targetFilter`, `modelFilter`, and the other filters are not reset when `store.openedProject` changes. Test: select target A in project 1, switch to project 2 (target A is not in its list), and expect the list to be empty with no visible reason. This is a plausible real bug. Component tier.
- **Race on project switch.** `loadVulnerabilities` has no request cancellation or project-id check. Test: start a load for project 1, switch to project 2, resolve project 2 first, then resolve project 1. Expect project 2's data to stay. Currently project 1 overwrites it. Component tier with a controllable mock for `getAllVulnerabilitiesInProject`.
- **API error is silent.** `result.data ?? []` turns an error into an empty list, which shows "no vulnerabilities" with no error. Test a `{ error }` response and check the empty-state text, which documents the current behavior. Component tier.
- **`targetName()` falls back to the raw id** when the target is not found. Test an unknown `found_in` renders the id.
- **`onUpdated` / `onDeleted`** replace or remove by id. Test an update for an unknown id is a no-op, and a delete of the last item shows the empty-state message. Component tier.
- **Empty-state text also appears when filters exclude everything.** Test that it still renders (no distinction is made). Low priority.

## VulnerabilityCard.vue

- **Missing score renders as "0.0".** `(cvss4_score ?? 0).toFixed(1)` shows "0.0 — <severity>" when the score is null or undefined. Tests: null score, undefined score, 0 score, 9.8 score. A null score probably should not show 0.0. This is the most likely real display bug in these files. Component tier.
- **Severity class and label.** `severityClass` is `severity-${severity}`, and the label key is `vulnerabilities.severity_${severity}`. Test that each of the five SEVERITY_LEVELS yields the matching class, and that an unknown or missing severity yields a class with no color and a missing translation key. Tier: component, with vue-i18n in a mode that reports missing keys.
- **Vector fallback.** Empty string and null `cvss4_vector` both show `no_vector`. Test `"   "` (whitespace-only) too. It is currently shown as blank, not as the fallback. Component tier.
- **Model fallback.** `found_by_model` falsy shows `unknown_model`. Test empty string and null. Component tier.
- **PoC is rendered as text.** Mustache escapes by default. Test that `<img onerror>` or `<script>` in `proof_of_concept` renders as text and does not create DOM nodes. The PoC is LLM-generated content, so this is a real security regression test, not a tautology. Component tier.
- **Delete flow.** Test: (a) success emits `deleted` with the id and closes the dialog; (b) `result.error` shows the failure toast, keeps the dialog open, and does not emit; (c) double-click while `deleting` is true sends only one request; (d) `deleting` resets in `finally` after both success and failure. Component tier with `@/api` and `vue3-toastify` mocked.
- **Edit flow.** `onUpdated` closes the dialog and re-emits `updated`. Test the card forwards the event and sets `showEdit` to false. Component tier.
- **Delete dialog cancel.** The "No" button is disabled while deleting, but otherwise sets `confirmDelete` to false. Test that it does not fire a request. Low priority.

## VulnerabilityEditDialog.vue

- **Validation is inline `isValid`** (name, PoC, and vector must be non-empty after trim). It is not exported. Test blank, whitespace-only, and valid values for each field, and that Save is disabled when any one is blank. Tier: component (the computed is only reachable through the rendered button). A helper extracted to pure logic would make this cheaper.
- **Inconsistent trimming on save.** The vector is sent as `localVector.value.trim()`, but `name` and `proof_of_concept` are sent untrimmed (lines 118-120). Test: name `"  foo  "` sends `"  foo  "` to the API. This is either a bug or an undocumented choice; the test should pin whichever behavior is intended. Component tier with `updateVulnerability` mocked.
- **No CVSS v4 vector format validation.** Any non-empty string is accepted, including `"abc"`. Test that the save request is still sent for an invalid vector, so the gap is visible. If format validation is added later, this test is the one that changes.
- **Severity and score are not updated locally.** The save body has no severity or score. The UI emits `result.data`, so the card shows whatever the server returns. Test: after save, the emitted `updated` payload equals the server response, not a locally merged object. Also test that the severity radios are all `disabled` and that the checked radio equals `props.vulnerability.severity`.
- **Null vector at open.** `localVector` starts as `""` when `cvss4_vector` is null, so Save is disabled until a vector is typed. Test that a legacy vulnerability with no vector cannot be saved without entering one. This is a usability regression check. Component tier.
- **Initial values are copied once** into refs (lines 97-100). If the `vulnerability` prop changes while the dialog is open, the form keeps the old values. Test a prop change while open. Low priority, since the card uses `v-if`.
- **Save guard and error path.** Test: (a) a second click while `saving` is true sends one request; (b) `result.data` missing shows the save-failed toast and keeps the dialog open; (c) success emits `updated` with `result.data` and closes via `visible`; (d) `saving` resets in `finally`. Component tier.
- **Cancel** sets `visible` to false. Test that it does not emit `updated` and sends no request.
- **Tooltip interpolation** uses the same `?? 0` score as the card, so the null-score "0.0" bug also appears in the tooltip text. Test with a null score.

---

## Testability blockers

1. **Filter, sort, and validation logic is inline in components.** `filteredVulnerabilities`, `distinctModels`, and `isValid` are not exported. Most of the logic is only reachable by mounting, which is slower and more fragile. Extracting them to a `.ts` module would allow pure-logic tests.
2. **Mounting needs several mocks:** `useI18n` (vue-i18n, with missing-key reporting), `vue3-toastify` (including `toast.POSITION`), `@/api` (`getAllVulnerabilitiesInProject`, `deleteVulnerability`, `updateVulnerability`), and the Pinia store `useMomosStore` (`openedProject`, `getProjectsTargets`, `loadTargets`). `createTestingPinia` with stubbed getters/actions should cover the store.
3. **Reusable `Dialog.vue` and `Tooltip.vue`** are used in the card and dialog. If Dialog teleports to `body`, component tests will need `attachTo` or a teleport stub.
4. **Severity color is only in global CSS** (`main.css`). Component tests can assert the class name but not the color. Color tests would need a visual or CSS-level check and are out of scope for unit tests.
5. **Async races** (project switch, double submit) need controllable promises in the API mock. This is doable but must be planned.
6. **Stale comment in types.ts** (SEVERITY_LEVELS "drives the severity filter dropdown") points to a filter that does not exist. Not a blocker, but it should be resolved before writing filter tests.
