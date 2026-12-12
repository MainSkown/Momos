# Crawler report: `dashboard/src/components/HistoryPage/*`

## Scope and method
Read all six files in `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/` in full: historyUtils.ts (64 lines), HistoryPage.vue (21), HistoryList.vue (141), SessionCard.vue (196), SessionDetail.vue (367), SessionLogs.vue (322). Also checked, read-only: Dialog.vue (uses Teleport to body), en.ts locale keys (time.hours_minutes, attack_vectors.status_* for all five VECTOR_STATUS_ORDER entries, vulnerability_count_one/_other all exist), and momos_store.ts deleteSession (throws unless status 204, then removes the session from `sessions`).
Not verified: that the CSS classes used in OUTCOME_CLASS (text-active, text-gray, severity-medium/high/critical) exist in main.css. A grep-based test could cover that.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/historyUtils.ts

- formatDuration(totalSeconds, t), pure logic:
  - WHAT: 0 -> "0s"; 59.9 -> "59s"; 60 -> "0h 01m" (the seconds branch ends exactly at 60, so no seconds are shown from 60 on); 3599 -> "0h 59m"; 3600 -> "1h 00m" (minutes zero-padded).
  - WHY: pins the off-by-one at the minute boundary and the padStart. A regression here would show "1h 0m" or "60s".
  - Use the real en.ts translation for "{hours}h {minutes}m" in one test, so the test checks rendered output and not just the parameters passed to t.
- formatDuration negatives: -5 and -0.5 -> "0s" (Math.max clamp). WHY: a clock skew between server active_seconds and the client must not render "-5s".
- formatDuration non-finite inputs: NaN currently yields "NaNs"; Infinity yields "Infinityh NaNm". Callers guard only null/undefined (`?? 0`), so this is an unhandled edge. Add a test that documents the expected behavior and a fix if you decide the function should guard it.
- formatDateTime(iso), pure logic:
  - WHAT: null, undefined, and "" -> "—".
  - WHAT: "not-a-date" and whitespace-only " " -> currently return "Invalid Date". The header comment claims the guard stops "Invalid Date", but only falsy values are guarded. Expected: "—" for any unparseable input. This is a real bug the test would catch.
  - WHAT: a valid ISO string returns a non-empty string that is not "Invalid Date". Avoid asserting the exact string: the output depends on the runtime locale and TZ (toLocaleString() with no args). Set TZ in the test config if you need exact output.
  - WHY: a backend timestamp without a timezone suffix (for example "2026-10-17T10:00:00" with no Z) is parsed as local time, so the displayed time shifts. Check backend serialization and add a test with the real format once known.
- OUTCOME_LABEL_KEYS / OUTCOME_CLASS: the Record<TestSessionOutcome, ...> type already enforces full coverage at compile time, so a runtime test that just checks keys exist is mostly tautological. Worth a single test that every label key resolves in en.ts (catches a renamed key silently showing the raw key).

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/HistoryList.vue

- sortedSessions (inline computed, not exported). Tier: component (mock the store getSessions), or pure if extracted.
  - WHAT: mixed list [finished(new), running(old), failed, running(newer)] -> both running sessions first in their original relative order, then the rest in original order.
  - WHAT: a running session with an older started_at than every finished session still sorts to the top.
  - WHY: pins the "running on top" rule the comment says is intentional. A regression that sorts by outcome or reverses order would break the page's main affordance.
- Filter -> request mapping in reload(): targetFilter "" and outcomeFilter "" must send undefined, not "" (assert loadSessions was called with target_id: undefined, outcome: undefined). WHY: an empty string may be sent as an actual filter and return nothing.
- Project-switch double fetch: when a filter is active and openedProject changes, the project watcher calls reload() directly and also resets the filters, which fires the watch([targetFilter, outcomeFilter], reload) watcher. Test: with a non-empty filter, switch project and assert loadSessions call count. Expected 1, probably 2 today. WHY: redundant requests, and a possible race where the stale response wins.
- Stale responses: rapid filter changes call loadSessions several times with no sequencing. Test with deferred promises: resolve the latest call first, then the earlier one, and check the store ends on the latest filter's data. This lives in the store, but the component is where it shows up.
- targetName(targetId): returns the raw id when targets are not loaded yet. Test: with empty projectTargets the card gets the raw id, and after targets load it gets the name. Tests the documented fallback and catches an accidental empty-string fallback.
- Empty state: `no_sessions` shows whenever sortedSessions is empty, including during the initial load (no loading flag). Test: no-sessions text is not rendered before the first load resolves. Low severity, UX.
- onMounted with openedProject null: reload() returns early, but loadTargets(null) is still called. Test that no API call is made with a null project.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/HistoryPage.vue

- Tier: component. Renders HistoryList when selectedSessionId is null; a select event from HistoryList switches to SessionDetail with that session-id; the back event returns to the list. Stub both children and assert the props.
- WHY: this is the only navigation logic in the folder. A regression here blanks the whole tool.
- Note: selectedSessionId is not reset when the project changes. A stale detail view for project A could persist after a switch. Check the parent (MainPage) unmount behavior before writing a test for this.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/SessionCard.vue

- Outcome fallback mismatch (likely real bug): outcome is computed as `props.session.outcome ?? "running"`, so an undefined outcome shows the "running" label, the pulse dot, and disables delete. HistoryList's sort uses the raw `s.outcome === "running"` with no fallback, so the same card is not pinned to the top. Test: session with outcome undefined -> label/class say running, delete button is disabled, and the list does not pin it. Expect the two to disagree and decide which one is correct.
- Delete button disabled for running: the action-button has the disabled class and clicking it does nothing (onDeleteClick returns early, no Dialog). Test both the click and the title attribute ("delete_running_disabled" vs "delete").
- click.stop: clicking the delete button on a non-running card opens the confirm dialog and does NOT emit select. Test that select was not emitted. WHY: a regression here navigates to the detail page on every delete click.
- Card root click emits select with session.id. Test with a non-button area of the card.
- Confirm flow, success: deleteSession resolves -> toast.success, `deleted` emitted with the id, dialog closed (confirmDelete false). Mock vue3-toastify and assert the call.
- Confirm flow, failure: deleteSession rejects -> toast.error, `deleted` NOT emitted, dialog stays open, `deleting` returns to false so the buttons re-enable. Test all four.
- Double-submit guard: clicking Yes twice while deleting -> deleteSession called once.
- Label/class mapping per outcome: for each outcome, the rendered tag has the OUTCOME_CLASS class and the translated label. The running-dot span renders only when outcome is "running". Use the real OUTCOME maps so it is not tautological.
- Duration: active_seconds undefined -> the card shows "0s" (formatDuration with the `?? 0` fallback).
- Dialog is Teleported to body (see blockers), so tests must query document.body for the Yes/No buttons.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/SessionDetail.vue

- loadSessionData() chain: loadSessionDetail -> loadTargets(detail.project_id ?? openedProject) -> loadVectors. Test: if loadSessionDetail rejects, loadError is true and the retry button shows; clicking retry clears the error and re-runs all three calls.
- Real bug, vector error swallowed: loadVectors does `vectors.value = result.data ?? []` and never checks result.error. The catch comment says these functions throw on failure, but loadVectors does not. Test: getTestSessionAttackVectors returns { error } -> loadError should become true. Expected: error state. Current behavior: the list silently shows the empty-state text.
- Error view precedence: when loadError is true the template shows the error view even if `detail` is already loaded (loadTargets/loadVectors failed after detail succeeded). Test that the error view is shown, and that the retry path leads to the detail view.
- Loading placeholder: before detail loads and with no error, the "…" placeholder is shown. Test it.
- resultSummaryItems (inline computed):
  - WHAT: vector_counts {pending:2, tested_vulnerable:0, inconclusive:1} -> exactly two items, in VECTOR_STATUS_ORDER order (pending before inconclusive), zero counts omitted.
  - WHAT: vulnerability_count 0 -> no vulnerability item; 1 -> the _one key ("1 vulnerability found"); 2 -> the _other key.
  - WHAT: a vector_counts key not in VECTOR_STATUS_ORDER (for example a new backend status) is silently dropped. Write a test that documents this so a new backend status does not go unnoticed.
  - WHY: this is the summary line on the page; the singular/plural branch and zero-suppression are easy to break.
- budgetLabel boundaries: time_budget_seconds 0 and null -> "(no budget)" label; 59 -> "of 59s"; 3600 -> "of 1h 00m". Note that 0 is treated as no budget because the check is falsy.
- Config snapshot by pipeline mode:
  - multi_agent: shows max_concurrent_agents, and the orchestrator/scouting/pentesting/reporting lines. The base-model line must NOT appear.
  - single_agent: shows base_model_name, and the multi-agent lines must NOT appear.
  - Missing model names render "—". Also test max_concurrent_agents = 0 renders "0" (no falsy short-circuit).
- Vector click (onSelectVector): jumpToRunId = assigned_run_id ?? discovered_by_run_id ?? null, and activeTab switches to "logs". Test: a vector with neither id -> the tab still switches but jumpToRunId is null.
- Real bug, repeated jump is ignored: jumpToRunId is a plain ref, and SessionLogs watches it, so clicking a second vector with the same run id does not change the value and the watcher does not fire. If the user changed the run filter in between, the filter is not reapplied. Test: click vector A (run X), set the run filter to "", click vector A again, then assert the logs run filter is X. Expect failure today.
- Tabs: both AttackVectors and SessionLogs are always mounted (v-show). Test that switching the radio toggles visibility without unmounting (the logs component stays mounted). Default tab is vectors.
- targetName fallback: targets are loaded after detail, so the raw target_id shows briefly. Low severity; a test can assert the id fallback only.

## /home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/HistoryPage/SessionLogs.vue

- fetchPage request params: empty role/run/type/q must be sent as undefined. Test with a mocked getTestSessionLogs and assert the args.
- from_end on reset: resetAndLoadLast calls fetchPage(0, 200, true) and then uses page.offset. Test that entries/offset/total come from the response and that scrollToBottom is called after nextTick (stub LogEntryList).
- loadOlder offset math (pure, extract or assert via mock call args):
  - offset 450 -> request offset 250, limit 200.
  - offset 150 -> request offset 0, limit 150.
  - offset 0 -> no request.
  - WHY: the arithmetic for paging backwards is easy to get wrong and would skip or duplicate entries.
- Real bug, stale responses after a filter change: resetAndLoadLast does not check `loading` and has no request sequencing. Test: start loadOlder (deferred), change a filter (triggers resetAndLoadLast), then resolve the old loadOlder request. Its items get prepended onto the new filter's entries. Also test two quick filter changes resolved out of order; the final entries should come from the last filter. This is a likely real bug.
- Error handling inconsistency: resetAndLoadLast catches errors and clears entries silently (console.error only). loadOlder and loadNewer have try/finally with no catch, so when fetchPage throws, the rejection escapes the click handler as an unhandled promise rejection. Test: a mocked error response -> loadOlder/loadNewer reset `loading` to false and do not leave the buttons disabled. Check for an unhandled rejection.
- rangeLabel: total 0 -> "0 / 0"; offset 0, 200 items, total 450 -> "1–200 / 450"; offset 250, 200 items, total 450 -> "251–450 / 450". Edge: empty items with total > 0 yields an inverted range like "251–250 / 450". Test the empty-page case.
- hasMoreNewer boundary: offset + length === total -> Load newer disabled; one less -> enabled. Button disable states for Load older (offset <= 0) and Load newer.
- loadNewer: no-op when !hasMoreNewer or while loading. Test that a second click while loading issues no request.
- Search debounce (fake timers): typing "a", "ab", "abc" within 350 ms -> exactly one request after 350 ms. Unmount before the timer fires -> no request. WHY: this catches a missing clearTimeout on unmount, which would call a fetch on an unmounted component.
- jumpToRunId watcher: a non-null id sets runFilter to the id and clears roleFilter, and triggers one reload. Null or "" does nothing. Expected gap: typeFilter and searchQuery are not reset, so a vector jump can silently show an empty list when a stale search or type filter is active. Test that case and decide the desired behavior.
- Same-value jump bug: same as SessionDetail; the watcher does not re-fire for a repeated run id. Cross-reference that test.
- Jump before runs load: runFilter can be set to a run id that is not yet in `runs`, so the select shows blank while the filter is applied. Test that the select shows the matching option once runs resolve.
- runLabel(run): role null -> "?" prefix; agent_run_id truncated to 8 chars plus "…". Pure logic if extracted.
- roleLabel(role): `role in ROLE_LABEL_KEYS` uses the `in` operator, which also matches prototype keys. roleLabel("constructor") or roleLabel("toString") calls $t(undefined) instead of returning the raw string. Low likelihood, but it is a real pure-logic edge. Use hasOwnProperty or Object.hasOwn.

## Testability blockers
- Dialog.vue (used by SessionCard) wraps its content in Teleport to body. Component tests must query document.body (or use a Teleport stub) to reach the confirm buttons. Not a hard blocker, but it affects every SessionCard delete test.
- Business logic is inline in components and not exported: sortedSessions (HistoryList), resultSummaryItems and budgetLabel (SessionDetail), and the loadOlder offset math, rangeLabel, and runLabel (SessionLogs). The pure-tier tests in this report are only possible after extracting these into historyUtils.ts or a sibling module. Otherwise they can only be tested through mounted components.
- formatDateTime calls toLocaleString() with no locale or timezone argument, so exact-string assertions are environment-dependent. Either set TZ and locale in the test setup or assert only the "—" and "Invalid Date" cases.
- Components depend on the Pinia store (`@/store/momos_store`), the generated `@/api` functions (getTestSessionLogs, getTestSessionRuns, getTestSessionAttackVectors), vue3-toastify, and vue-i18n's useI18n. Tests need createTestingPinia (or a mocked store), mocked API modules, a mocked toast, and an i18n instance with the real en.ts (or a $t stub). These are setup costs, not blockers.
- SessionLogs relies on LogEntryList's exposed scrollToTop/scrollToBottom/getScrollHeight/getScrollTop/setScrollTop. jsdom has no layout, so these must be stubbed for the loadOlder scroll-compensation path to be testable.
- SessionLogs and SessionDetail import heavy children (LogEntryList, AttackVectors). Stub them for most tests and mount them only in an integration-level test.
- No data-testid attributes in any of these components; tests would have to select by class or text. Adding data-testid to the delete button, outcome tag, and load buttons would make tests more robust.
- SessionLogs uses setTimeout for search debounce, so tests need fake timers.
