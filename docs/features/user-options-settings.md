# User Options Settings

## Summary
Wires up the currently-empty "User Options" tab in the Settings dialog (`USER_SETTINGS_KEYS.USER_OPTIONS`, stubbed in `dashboard/src/components/tools.ts`, never rendered in `SettingsDialog.vue`). It adds three groups of global, user-wide preferences — desktop notifications for agent/vulnerability events, an accent color picker for the app's theme, and the process-wide agent concurrency cap (currently a `.env`-only, restart-required value) — backed by a new backend settings table, since this is a single-user local tool with no existing user-settings persistence of any kind.

## Goals
- Let the user get notified (via the browser Notification API) when an agent finishes, is paused awaiting input, errors, or files a new vulnerability — without having to keep the tab focused to see a toast.
- Let the user change the app's accent color away from the default red, via a small set of predefined presets.
- Let the user raise or lower the global "how many agent LLM instances may run at once across the whole backend" ceiling (today `Settings.GLOBAL_MAX_CONCURRENT_AGENTS`, `.env`-only, requires a backend restart) directly from Settings, and make a project's own "Max Concurrent Agents" field tell the user when it's being silently capped by that global ceiling instead of staying quiet about it.
- All three preference groups apply instantly and persist across sessions/devices via the backend (not just the current browser's storage).

## Non-goals
- No per-project override of these settings — they are global to the app, distinct from the existing per-project settings in `ProjectSettingsPage.vue` (pipeline mode, models, allowed tools, etc.). A project's own `max_concurrent_agents` field is unchanged in meaning — it still just can't exceed the (now also editable) global cap.
- Not changing how a project's effective concurrency is computed (`effective_slots = min(project's max_concurrent_agents, global cap)`) — only making the global cap editable from the UI and making the clamp visible instead of silent.
- No custom/arbitrary color picker (hex input, swatches) — only a fixed list of presets.
- No change to vulnerability severity colors (`--status-critical`, `--status-high`, `--status-medium`, `--status-low`, `--status-active`/`--status-success`) — these stay fixed regardless of accent color.
- No sound notifications, no toast-visibility toggles — the only new channel is the browser Notification API.
- No click-to-navigate behavior on the notification itself (e.g. jumping to the project/vulnerability) — out of scope for v1.
- No multi-language support added as part of this feature (locale scaffolding exists but only `en` is populated today — unrelated to this feature).

## Changes

### Backend / API
- [ ] Add a `UserSettings` SQLModel schema (new file, e.g. `backend/src/schemas/user_settings_scheme.py`), modeled as a singleton row (single-user app, no auth/account concept) with:
  - `notify_agent_finished: bool`
  - `notify_vulnerability_found: bool`
  - `notify_agent_paused: bool`
  - `notify_agent_error: bool`
  - `accent_color: str` (one of a fixed set of preset ids)
  - `global_max_concurrent_agents: int`, seeded from the current `settings.GLOBAL_MAX_CONCURRENT_AGENTS` (`.env`) value when the singleton row is first created, so a fresh install behaves exactly as it does today until someone changes it in Settings.
- [ ] Replace the fixed-size `_global_agent_semaphore = asyncio.Semaphore(settings.GLOBAL_MAX_CONCURRENT_AGENTS)` in `backend/src/core/agent/run_registry.py` with a dynamically-adjustable mechanism that reads the current `UserSettings.global_max_concurrent_agents` value on each `acquire_agent_slot` call, mirroring the `_project_slot_counts` / `_project_slot_condition` pattern already used a few lines below it for the exact same reason ("a fixed-size Semaphore constructed once wouldn't reflect a project's max_concurrent_agents setting changing at runtime" — now true of the global cap too). Without this change, editing the setting in the UI would have no effect until the backend process restarts, which defeats the point of exposing it as a live setting.
- [ ] Register the new schema in `backend/src/core/database_manager.py` (import + `SQLModel.metadata.create_all` picks it up automatically; add an idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for any future column the same way existing `projectsettings` columns are patched, per this project's no-migration-tool convention).
- [ ] Add a `UserSettingsService` (e.g. `backend/src/services/user_settings_service.py`) that lazily creates the singleton row on first read if it doesn't exist yet, using the defaults below.
- [ ] Add a `user_settings_router.py` with:
  - `GET /user-settings` (`operation_id="GetUserSettings"`) → returns the singleton row, creating it with defaults if missing.
  - `PUT /user-settings` (`operation_id="UpdateUserSettings"`) → validates `accent_color` is one of the known preset ids (400 otherwise) and `global_max_concurrent_agents >= 1` (400 otherwise), updates and returns the row.
  - Follow the existing `project_router.py` GET/PUT settings pattern (validation before mutation, specific `HTTPException` messages).
- [ ] Register the new router in the FastAPI app alongside the other routers.
- [ ] Regenerate the frontend's generated API client (`dashboard/src/api`) from the new OpenAPI schema so `getUserSettings`/`updateUserSettings` functions exist, matching how `getDownloadableModels` etc. are generated today.

### UI / frontend
- [ ] Create `dashboard/src/components/Settings/UserOptions.vue` and render it in `SettingsDialog.vue` when `selectedSettings === USER_SETTINGS_KEYS.USER_OPTIONS` (currently only `AISettings` is wired up).
- [ ] **Notifications section**: four independent toggle switches, one per event (agent finished, vulnerability found, agent paused/needs input, agent error). Each toggle:
  - Reflects `UserSettings` state, loaded on mount via `GetUserSettings`.
  - On flipping to **on**: if `Notification.permission` is not already `"granted"`, call `Notification.requestPermission()` lazily at that moment (not upfront when the tab/section opens).
    - If granted: enable the toggle and persist via `UpdateUserSettings`.
    - If denied: show a toast explaining notifications are blocked (and that the user can re-enable via browser site settings), and snap the toggle back to off (do not persist it as on).
  - On flipping to **off**: just persists immediately, no permission involved.
  - Changes auto-save (no explicit Save button), following the same "Saving…" / "Saved" / "Save failed" autosave UX already used in `ProjectSettingsPage.vue` (reuse `settings.autosave_saved` / `autosave_saving` / `autosave_error` i18n keys).
- [ ] **Appearance section**: accent color picker with 5 preset swatches — Red (current/default), Blue, Green, Purple, Orange. Clicking a swatch:
  - Applies instantly as a live preview (re-themes the whole app immediately).
  - Auto-saves via `UpdateUserSettings` in the background, same autosave UX as above.
- [ ] Wire a small "apply theme" helper (e.g. in `main.ts` or a new composable) that sets a `data-accent="<preset-id>"` attribute on `<html>` (or similar) and have `dashboard/src/assets/main.css` define per-preset overrides for the red-derived variable family: `--red-primary`, `--red-dark`, `--red-darker`, `--red-hover`, `--red-light`, `--red-lighter`, `--border-primary`, `--border-secondary`, `--border-subtle`, `--shadow-red-strong/medium/subtle/weak`, `--hover-bg`, `--active-bg`, `--disabled-bg`. Leave the `--status-*` severity variables untouched by any preset.
- [ ] Apply the persisted accent color on app load (fetch `GetUserSettings` once at startup, e.g. in `main.ts` or `App.vue`, before/as the app mounts) so there's no flash of the wrong color.
- [ ] **Performance section**: a single numeric field, "Global Max Concurrent Agents" (`min="1"`, `inputmode="numeric"`, same pattern as `ProjectSettingsPage.vue`'s existing `max_concurrent_agents` input), bound to `UserSettings.global_max_concurrent_agents`. Auto-saves on blur/change via `UpdateUserSettings`, same autosave UX as the other two sections. Include a short explanatory line under the label (e.g. "The hard ceiling on how many agent runs can be active at once across every project — limited by your hardware.") so it's clear this isn't a per-project setting.
- [ ] In `ProjectSettingsPage.vue`, next to the existing `max_concurrent_agents` field: fetch the current `global_max_concurrent_agents` (via `GetUserSettings`) and, whenever the project's own `max_concurrent_agents` value is greater than it, show an inline note (e.g. "Capped globally at {global_max_concurrent_agents} — raise this in Settings → User Options.") directly under the field. This is informational only — it does not block saving or clamp the value, since the backend already silently caps the *effective* concurrency the same way it does today; the note just makes that existing behavior visible instead of silent.
- [ ] Add new i18n strings under a `settings.*` or new `user_options.*` namespace in `dashboard/src/i18n/locales/en.ts` for the section headers, toggle labels, color preset names, and the new concurrency-cap field/note.

### Data / configuration
- [ ] New `UserSettings` table (see backend changes above) — single row, created lazily with defaults on first access.

## Behavior details
- **Defaults for a fresh install**: all four notification toggles default to **off**, `accent_color` defaults to `"red"` (today's current look). Toggles start off specifically because enabling is what triggers the permission flow — defaulting them on would mean the first page load either silently fails to notify or has to force a permission prompt the user didn't ask for.
- **Notification content**: each event type gets its own short title/body (e.g. "Agent finished" / "Run on <project name> completed"), reusing whatever project/agent name context is already available at the point the event fires (same call sites that currently show `agent_finish_failed`-style toasts, plus the success-path equivalents for finish/pause/vulnerability-found which may need adding if they don't already exist as discrete events).
- **Coexistence with toasts**: existing toast notifications for these events are unaffected — the browser notification is an additional channel, not a replacement.
- **Permission already denied at the OS/browser level before the user even opens the toggle**: `Notification.requestPermission()` will resolve to `"denied"` immediately without showing a prompt in that case; the same toast-and-snap-back handling applies.
- **`Notification` API unsupported** (very old browser): treat as denied — show the same explanatory toast, keep toggle off, don't crash.
- **Global concurrency cap default**: on a fresh install (no `UserSettings` row yet), `global_max_concurrent_agents` seeds from whatever `settings.GLOBAL_MAX_CONCURRENT_AGENTS` resolves to from `.env` (default `1`) — so nothing changes for existing deployments until someone actively raises it in Settings. The `.env` value becomes a first-run seed only; from then on the DB row is the live source of truth and the `.env` value is ignored.
- **Raising/lowering the global cap takes effect immediately**, without a backend restart, for any *new* `acquire_agent_slot` call — already-running agents that hold a slot are not forcibly stopped if the cap is lowered below the number currently in use; the lower cap just means no new slot is handed out until usage drops back under it (same degrade behavior a plain semaphore would have, just computed live instead of fixed at process start).
- **The per-project warning note is advisory only** — a project can still have `max_concurrent_agents` set higher than the global cap (e.g. in anticipation of raising the cap later); saving is never blocked by this.

## Edge cases
- Browser doesn't support the Notification API at all → toggle stays off, toast explains the feature isn't supported, no crash.
- User denies the permission prompt → toggle snaps back to off, toast explains how to re-enable (browser site settings), setting is not persisted as on.
- User later revokes notification permission at the OS/browser level after having enabled it in-app → next toggle interaction (or next attempted notification) should detect `Notification.permission !== "granted"` and fall back to the same denied-state handling rather than silently failing forever.
- `GetUserSettings` fails on load (backend error) → `UserOptions.vue` shows an error state (reuse `autosave_error`-style messaging) rather than defaulting to a possibly-wrong in-memory state; toggles/picker should be disabled until a successful load.
- `UpdateUserSettings` fails after a toggle/color change → revert the UI control to its last known-good state and show a "Save failed" message (matching the existing autosave error pattern).
- Rapid repeated clicks on different color swatches → last click wins; debounce or queue saves the same way project settings autosave already handles rapid field changes, if it does.
- User sets `global_max_concurrent_agents` to `0` or a negative number → rejected by the `PUT /user-settings` validation (400), field reverts, "Save failed"-style message shown; the hardware ceiling can never be fully disabled.
- A project's `max_concurrent_agents` exactly equals the global cap → no warning note shown (it's only "capped" when the project's own value is strictly greater than the global one).
- Global cap is lowered while a project is actively running at the old, higher effective concurrency → already-held slots keep running to completion/pause; only new slot acquisitions are held back by the new, lower cap (see Behavior details).
- Opening `ProjectSettingsPage.vue` for a project whose `max_concurrent_agents` already exceeds the current global cap (set before the cap was lowered, or before this feature existed) → the warning note shows immediately on load, not just after editing the field.

## Acceptance criteria
- Opening Settings and clicking "User Options" shows a tab with a Notifications section (4 toggles) and an Appearance section (5 color swatches), where previously nothing rendered.
- Turning on "Agent run finished" for the first time triggers a browser permission prompt; accepting it leaves the toggle on and persists; denying it leaves the toggle off and shows an explanatory toast.
- Triggering an agent-finished / vulnerability-found / agent-paused / agent-error event while the relevant toggle is on and permission is granted shows a browser notification, in addition to any existing toast.
- Clicking the "Blue" swatch immediately re-themes the app's red UI elements to blue, without a page reload, while vulnerability severity badges keep their current colors unchanged.
- Reloading the app (or opening it in a new browser/device) shows the previously chosen accent color and notification toggle states, confirming they're backend-persisted rather than per-browser.
- On a project whose "Max Concurrent Agents" field is set higher than the current global cap, `ProjectSettingsPage.vue` shows an inline note that it's capped globally and can be raised in Settings → User Options; the project value still saves successfully.
- Raising "Global Max Concurrent Agents" in User Options above a project's current effective concurrency lets that project's orchestrator actually start more concurrent sub-runs immediately, without restarting the backend.

## Decisions
- **Backend-persisted, not localStorage**: despite this being a single-user local app with zero existing localStorage usage, the user explicitly chose a new backend endpoint + DB table so settings survive browser data clearing and aren't tied to one browser. Mirrors the existing `ProjectSettings` GET/PUT pattern.
- **Per-event notification toggles**, not one master switch — more flexible (e.g. mute "finished" spam but keep "vulnerability found").
- **Browser Notification API only** as the channel — no sound, no toast-visibility toggle added.
- **Lazy permission request** on first toggle-on, not upfront when opening the Notifications section — avoids an unsolicited permission prompt just from opening Settings.
- **Denied permission snaps the toggle back off** and shows an explanatory toast, rather than letting the setting silently claim "on" while nothing fires — keeps the UI honest about actual state.
- **Severity/status colors are fixed** regardless of accent color — a "critical" vulnerability shouldn't visually read as "fine" just because the user picked a green theme.
- **5 presets**: Red (default/current), Blue, Green, Purple, Orange — predefined swatches rather than a free-form color picker, per explicit user request, since it's easier to implement while still giving real variety.
- **Instant apply + autosave** for color changes (and notification toggles) — no explicit Save button, matching the autosave UX already established in `ProjectSettingsPage.vue`.
- **Project-level settings (pipeline mode, models, allowed tools, etc.) are explicitly out of scope** here — those remain per-project in `ProjectSettingsPage.vue`; "User Options" is strictly global/user-wide preferences.
- **The global concurrency cap moves from `.env`-only to DB-backed + live-editable**, with the `.env` value kept only as the first-run seed default — because a restart-required `.env` edit defeats the point of surfacing "this can be changed in Settings" to the user.
- **The per-project warning is informational, not a blocker** — saving a project's `max_concurrent_agents` above the global cap already silently had no additional effect before this feature; this just makes that visible instead of changing the actual behavior.

## Open questions
- Exact hex/HSL values for the Blue/Green/Purple/Orange presets aren't chosen yet — needs a design pass (e.g. via the `momos-ui` skill) to pick values with similar saturation/contrast/accessibility to the current red palette, reusing the same derived-shade structure (`-dark`, `-darker`, `-hover`, `-light`, `-lighter`, border/shadow alphas).
- Whether every notification event (especially "vulnerability found" and "agent paused") already has a discrete success-path call site to hook into, or whether some of these are currently only inferred from toast error paths — needs a short code check during implementation (`AgentRunButton.vue`, `VulnerabilityCard.vue`, agent websocket handlers) to confirm where each event actually fires today.
- Where exactly to fetch `GetUserSettings` on app startup (`main.ts` vs. `App.vue` vs. a dedicated store/composable) — left to the implementer to match existing app-bootstrap conventions.
- Exact wording of the "capped globally" note in `ProjectSettingsPage.vue`, and whether it should also show (in a softer form) when the project's value *equals* the global cap, to pre-empt confusion before the user even raises it further — left as a copy decision, default is to only show it when strictly exceeded (see Edge cases).
- Whether an upper sanity bound should exist on `global_max_concurrent_agents` (e.g. refusing something absurd like 10,000) beyond the `>= 1` check — not specified; left to the implementer, no hint in the existing code that one is needed today.

## Relevant code
- `dashboard/src/components/Settings/SettingsDialog.vue` — tab switcher, needs the new `UserOptions` branch.
- `dashboard/src/components/tools.ts` — `USER_SETTINGS_KEYS`, `user_settings` array (tab already listed).
- `dashboard/src/components/Settings/AISettings.vue` — existing settings-tab component to mirror structurally.
- `dashboard/src/components/ProjectSettingsPage/ProjectSettingsPage.vue` — existing autosave UX pattern ("Saving…"/"Saved"/"Save failed") to reuse.
- `dashboard/src/assets/main.css` — `:root` CSS variables defining the current red palette; needs per-preset override blocks.
- `dashboard/src/i18n/locales/en.ts` — `settings.*` namespace for new strings.
- `backend/src/routers/project_router.py` — GET/PUT settings endpoint pattern to mirror.
- `backend/src/schemas/project_scheme.py` — `ProjectSettings` SQLModel to mirror for the new `UserSettings` schema.
- `backend/src/core/database_manager.py` — where new schemas are registered and idempotent `ALTER TABLE` patches live.
- `backend/src/services/project_service.py` — service-layer pattern to mirror for `UserSettingsService`.
- `backend/src/core/config.py` — `Settings.GLOBAL_MAX_CONCURRENT_AGENTS`, the current `.env`-only value to use as the first-run seed.
- `backend/src/core/agent/run_registry.py` — `_global_agent_semaphore`, `acquire_agent_slot`, and the `_project_slot_counts`/`_project_slot_condition` pattern to mirror so the global cap can change at runtime too.
- `backend/src/services/agent_service.py:753-762` — where a project's effective concurrent-agent ceiling is currently checked/acquired.
- `backend/src/core/agent/roles/tools/orchestrator_tools.py:231-270` — where the orchestrator acquires per-sub-run agent slots using `max_concurrent_agents`.
- `dashboard/src/components/ProjectSettingsPage/ProjectSettingsPage.vue:167-177` — existing `max_concurrent_agents` field/markup to add the warning note next to.
