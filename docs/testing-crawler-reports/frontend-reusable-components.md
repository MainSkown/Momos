# Crawler report: `dashboard/src/components/reusable/*`

All five files read in full. Paths are absolute under `/home/mainskown/Pulpit/Coding/Momos/dashboard/src/components/reusable/`. Where a claim depends on jsdom or browser behavior it was not run, so treat those items as hypotheses to confirm when the test is written.

## ContextUsageRing.vue

- **Color thresholds are strict `>`, so the exact boundaries are the cases to test.** Use usedTokens/contextWindow of exactly 0.7 (expect `--status-success`), 0.7001 (expect `--status-medium`), exactly 0.9 (expect `--status-medium`), and 0.9001 (expect `--status-critical`). Why: an off-by-one flip to `>=` changes the color at the boundary and nothing else catches it. Tier: pure logic if `fraction`/`ringColor` are extracted, otherwise component.
- **Label and color can disagree.** The color uses the unrounded fraction, but `percentLabel` is `Math.round(fraction*100)`. For example, 9001/10000 gives a critical color with a "90%" label, and 9000/10000 gives a medium color with a "90%" label. Test that the displayed percent and the color are consistent at the rounding edge (for example 0.8951 rounds to 90% but must not show the 90% color band). Decide the intended behavior first; this is a probable inconsistency, not confirmed. Tier: pure logic.
- **Clamping.** `usedTokens > contextWindow` must clamp the fraction to 1 (dashOffset 0, label 100%). Negative `usedTokens` must clamp to 0. Why: overflow is a real case when the backend reports more tokens than the window. Tier: pure logic.
- **`contextWindow` of 0 returns fraction 0 with no division.** Test that 0 does not produce NaN or Infinity in `dashOffset`. Tier: pure logic.
- **NaN input is not guarded.** If `usedTokens` is NaN, `Math.min(1, Math.max(0, NaN))` stays NaN, so `dashOffset` becomes NaN, the color falls through to success, and the label becomes NaN. Test this to pin down the behavior or to drive a guard. Tier: pure logic.
- **`dashOffset` endpoints.** At fraction 0 the offset equals the circumference (empty ring). At fraction 1 it is 0. Tier: pure logic.
- **Tooltip message format.** `Context used: X / Y tokens (P%)` uses `toLocaleString()`. Assert on the structure with a fixed locale set in the test config, not on literal digit grouping. Tier: component (the message is passed to Tooltip).
- **Undefined `contextWindow` crashes.** `!props.contextWindow` guards the fraction, but `tooltipMessage` calls `props.contextWindow.toLocaleString()` unguarded, so an undefined prop throws during render. Test this as a robustness check. Tier: component.

## Dialog.vue

- **Overlay-only dismissal.** Clicking the overlay (`@click.self`) sets `visible=false` when `closeOnOutsideClick` is true. Clicking inside `.dialog-content` must not close it, including clicks on child elements, because `.self` only matches the overlay itself. Why: a `@click` regression would close the dialog on every click inside it. Tier: component.
- **`closeOnOutsideClick=false` keeps the dialog open** when the overlay is clicked. Tier: component.
- **`noCloseButton` hides the ✕ button.** With `noCloseButton=true` no button should render, and with it false the button sets `visible` to false. Tier: component.
- **`showTitle=false` removes the whole header**, including the close button, since the button lives inside the `v-if="showTitle"` header. Test that the close button disappears with the header. This is a real coupling: `showTitle=false` with `noCloseButton=false` leaves the user with no way to close. Tier: component.
- **Title slot overrides the `title` prop.** Passing a `title` slot must replace the `<h3>` fallback, and the `title` prop must render only when the slot is absent. Tier: component.
- **`v-model:visible` round trip.** Verify that closing from inside updates the parent through defineModel, and that opening after close works. Tier: component.
- **Gap, not a test:** there is no Escape-key handler and no focus trap. Note it in the test plan so it is not forgotten.

## HoverMenu.vue

- **Hide-grace-period handoff (the main logic).** With fake timers: leaving the trigger and entering the panel within 150ms must keep `visible` true. Leaving the trigger and staying out for 150ms must hide it. Re-entering the trigger before the timer fires must cancel the hide. Leaving the panel must schedule a new hide. Why: this is the bug the comment describes, where the panel would close before the pointer reaches it. Tier: component (fake timers).
- **`scheduleHide` debounces.** Calling it twice within 150ms must reset the timer, so the hide happens 150ms after the last call and not the first. Tier: component.
- **`parsePixels` misparses non-px units.** `parseFloat("20rem")` returns 20, which is then used as a pixel width for the clamp. `"max-content"` falls back to 320. Test that a rem value is either converted or documented; as written it gives a 20px clamp. Confirm whether any caller passes rem before treating it as a live bug. Tier: pure logic (needs extraction or an exported helper).
- **Horizontal clamp.** Mock `getBoundingClientRect` and `window.innerWidth`. Trigger at left=0 should give left=24. Trigger at the right edge should give `innerWidth - effectiveMaxWidth - 24`. Test that the clamp uses the configured max width, not the actual rendered width. Tier: component (mocked rect) or pure logic if extracted.
- **`top` is `rect.bottom + 6`.** Tier: component.
- **Stale position on scroll or resize.** Position is computed only inside `show()`. If the page scrolls while the panel is open, the `position: fixed` panel stays where it was and detaches from the trigger. Test that a scroll while visible repositions it, or document that it does not. This will probably fail as written. Tier: component.
- **Keyboard access.** There are no focus or blur handlers, so the menu cannot be opened from the keyboard. Note as a gap.

## Tooltip.vue

- **Horizontal clamp at both edges.** With `maxWidth` 280, the halfWidth is 140, so `minX` is 164 and `maxX` is `innerWidth - 164`. A trigger at x=0 must clamp to 164. A trigger at the right edge must clamp to `innerWidth - 164`. A centered trigger must give `x = desiredX` and an `arrowOffset` of 0. Tier: pure logic if extracted, otherwise component with mocked rect.
- **Arrow offset.** When clamped, `arrowOffset` must equal `desiredX - clampedX` so the arrow still points at the trigger. It must be capped at `halfWidth - 12`. When `effectiveMaxWidth` is under 24, the cap is 0 (`Math.max(0, ...)`). Tier: pure logic.
- **`parsePixels` shares the same misparse as HoverMenu.** `"20rem"` gives 20, so the clamp uses a 10px halfWidth. Test it alongside the HoverMenu case.
- **No vertical clamp or flip.** `y = rect.top - offset`, and the CSS transform moves the box up by 100%. A trigger near the top of the viewport (for example rect.top=5) puts the box offscreen. Test this and decide whether to add a flip. Tier: component.
- **`tooltipStyle.maxWidth` string.** Assert the produced `min(280px, calc(100vw - 48px))` string. jsdom will not evaluate `min()`/`calc()`, so assert on the inline style value, not computed style. Tier: pure logic if extracted.
- **`mousemove` keeps recalculating while hidden.** This is harmless but wasteful, so it is low priority to test.
- **No scroll tracking.** Same staleness as HoverMenu, but the tooltip hides on mouseleave, so the impact is smaller.

## LogEntryList.vue

- **`dividerLabel` grouping by `agent_run_id`.** Test these cases:
  - Same run as previous: no divider.
  - Different run id, same role: divider.
  - Interleaved runs A, B, A: a divider at every switch.
  - First entry with a known role: divider (because `prevEntry` is undefined).
  - Unknown or missing role: no divider.
  - Null `agent_run_id` on both entries: no divider between them.
  - Label shape `"<Role label> (<8 chars>…)"`.

  Why: this is the only grouping logic in the file. Tier: component (the function is module-private, so either export it or mount and inspect the rendered `.log-section-divider`).
- **`isKnownRole` and `isKnownTool` use the `in` operator, which checks the prototype chain.** `"constructor"`, `"toString"`, or `"__proto__"` as a `tool_name` returns true. `toolLabel("constructor")` then returns the `Object` function instead of a string, and `toolIcon("constructor")` returns a function as the icon text. Test that `toolLabel("constructor")` returns `"constructor"` and that the icon falls back to `"build"`. This is a real bug, though the backend is unlikely to send these names. Tier: component (or pure logic if exported).
- **`toolLabel` and `toolIcon` fallbacks.** Null or empty `tool_name` gives `""` label and `"build"` icon. An unknown name gives the raw name as label and `"build"` icon. A known name maps to its icon. Tier: pure logic.
- **Entry-type branching.** `thinking` and `action` get their own row. Any other type, including an unknown string, renders as a tool card. Test an unknown type to lock in the fallback. Tier: component.
- **`formatTimestamp` with `showDate`.** With `showDate=false` the output is time only. With `showDate=true` it is `"<date> <time>"`. Assert the structure using fixed TZ and locale, not literal strings. Tier: component (or pure logic if exported).
- **Invalid timestamp.** `new Date("garbage")` makes `toLocaleTimeString` return "Invalid Date" without throwing. Test that the row still renders instead of breaking the layout. Tier: component.
- **Hour cycle.** `hour12: false` can render midnight as "24" in some engines. Test midnight with a fixed locale if this matters for users. Tier: pure logic. Low priority.
- **Auto-scroll on change.** With `autoScroll=true`, appending an entry sets `scrollTop` to `scrollHeight` after `nextTick`. jsdom's `scrollHeight` is 0, so stub it. Tier: component.
- **`autoScroll=false` must not scroll on change.** This is what History relies on when paging older entries. Tier: component.
- **Deep watch fires on in-place mutation.** Changing the content of the last entry (streaming updates) must also trigger scroll-to-bottom. Tier: component.
- **Exposed scroll API.** `getScrollTop`, `setScrollTop`, and `getScrollHeight` round-trip values. With no ref they return 0 and do not throw. Tier: component (via a parent ref).
- **`emptyText` with `??`.** An empty string `""` shows an empty message and does not fall back to the i18n default. Confirm that is intended. Tier: component.
- **Empty state and running indicator.** With no entries the no-logs message shows. With `isRunning` the indicator shows even when entries are empty. Tier: component.
- **Stale labels after a locale change.** `ROLE_LABELS` and `TOOL_LABELS` are built once at setup from `$t(...)`, so they do not update when the locale changes while mounted. Test by changing locale on a mounted component and checking the labels. This will probably fail. Tier: component (needs an i18n instance).
- **No virtualization exists.** Every entry is rendered and `deep: true` traverses the whole array on each change. Do not write virtualization tests. A performance test with a large entry count is a separate concern if it matters.

## Testability blockers

- **Teleport to `body`** in Dialog, HoverMenu, and Tooltip. Tests need `attachTo: document.body` or a Teleport stub.
- **Transition** in Dialog, HoverMenu, and Tooltip. Use the test-utils transition stub, or the `fade` and `*-fade` classes will not be observable.
- **Positioning depends on `getBoundingClientRect` and `window.innerWidth`.** jsdom returns zeros, so every clamp test needs mocked rects and viewport width.
- **Timers.** HoverMenu's hide grace period needs fake timers.
- **Computed styles.** HoverMenu's CSS `v-bind("props.maxWidth")` and Tooltip's `min()`/`calc()` are not evaluated in jsdom. Assert on the inline style string, not computed style.
- **Non-exported logic.** ContextUsageRing's `fraction`, `ringColor`, `percentLabel`, and `dashOffset` are internal to the `<script setup>`, so they can only be tested through mount. Recommend extracting `computeFraction`, `ringColorFor`, and `formatPercent` into a util module.
- **Duplicated clamp logic.** `parsePixels` and the viewport clamp are copy-pasted between HoverMenu.vue and Tooltip.vue, and they share the same `parseFloat` bug. Extract one shared helper (for example `clampToViewport(anchorCenterOrLeft, width, margin)` plus `parseCssPixels`) so one unit test covers both.
- **LogEntryList helpers are private.** `dividerLabel`, `toolLabel`, `toolIcon`, `formatTimestamp`, `isKnownRole`, and `isKnownTool` are not exported. Either export them from a `logEntryFormat.ts` module or test through mount.
- **i18n dependency.** LogEntryList calls `useI18n()` at setup and builds label maps from `$t`. Tests need a vue-i18n instance or a mocked `useI18n`.
- **Locale and timezone.** `toLocaleString`, `toLocaleTimeString`, and `toLocaleDateString` are used in ContextUsageRing and LogEntryList. Set a fixed `TZ` and locale in the test setup, or assert structure instead of exact strings.
- **Not checked:** existing test infrastructure (vitest config, test-utils installed, or an i18n test helper) was not looked for in the repo, so the blockers above are based on the component code alone.
