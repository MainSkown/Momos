# Implementation plan — Milestone 1: Project scope & authorization

Spec: [docs/features/project-scope-and-authorization.md](../features/project-scope-and-authorization.md)
(written via `describe-new-feature`, 2026-10-28). This plan breaks that spec
into subtasks per CLAUDE.md rule 1, each with its test (rule 2) and
difficulty/model assignment (rule 6). Per rule 1 this plan needs user
acceptance before any implementation subtask starts.

## Assumptions carried over from the spec

- No Alembic in this repo — `database_manager.py` uses
  `SQLModel.metadata.create_all()`, which picks up brand-new tables
  automatically. Since there's no backfill for existing data (confirmed:
  pre-1.0.0, single operator, existing projects can be deleted), the new
  `project_scope`/`authorization_acknowledgment` tables need no manual
  migration code — only the model definitions.
- `ProjectScope` is created atomically with `Project` (extending
  `ProjectRequest`/`ProjectService.add_project`), not via a separate
  "create project, then create scope" two-step — so a `Project` row can never
  exist without a `ProjectScope` row, which is what the spec's "mandatory at
  creation" acceptance criterion actually requires.
- `AuthorizationAcknowledgment` is append-only (mirrors no existing pattern
  exactly, but follows the same `Session`/SQLModel style as every other table
  in `database_manager.py`) — "latest row for this project" is the
  authoritative acknowledgment; nothing ever updates an existing row.

## Subtasks

### Backend

**B1 — `ProjectScope` and `AuthorizationAcknowledgment` schemas**
- **Changes**: New `ProjectScope` SQLModel table in `project_scheme.py` (1:1
  with `Project`, `project_id` as FK/PK, mirroring `ProjectSettings`'s own
  shape at lines 34-113): `host_range: str`, `port_range_start: int`,
  `port_range_end: int`. New `AuthorizationAcknowledgment` table: `id` (UUID
  PK), `project_id` FK, `acknowledged_by: str`, `description: str`,
  `acknowledged_host_range: str`, `acknowledged_port_range_start/end: int`,
  `created_at: datetime`. Request/response Pydantic variants following the
  `ProjectResponse`/`ProjectRequest` split. Extend `ProjectRequest` with
  `host_range`, `port_range_start`, `port_range_end` so project creation is
  atomic (see assumptions). A pure function `parse_host_range(value: str) ->
  set-like object` using `ipaddress.ip_network`/per-host parsing (single IP,
  CIDR, or comma-separated list, IPv4 and IPv6), plus a `host_count(value)`
  helper for the large-range warning (>254 hosts).
- **Test**: `tests/unit/schemas/test_project_scheme.py` — table instantiation
  round-trips; `parse_host_range` accepts a single IP, a CIDR block, and a
  comma-separated list, and rejects garbage input; `host_count` returns the
  right size for a `/24` vs a single IP.
- **Difficulty / model**: Hard — Sonnet. Mirrors `ProjectSettings`'s existing
  shape closely, but `parse_host_range` is new parsing logic worth getting
  right the first time.

**B2 — `db_manager` CRUD for scope/acknowledgment**
- **Changes**: `database_manager.py` — `add_project` extended to also persist
  the `ProjectScope` row in the same transaction (mirrors `add_target`'s
  single-insert style, but both rows must commit together). `get_project_scope`,
  `update_project_scope` (mirrors `get_project_settings`/
  `update_project_settings`'s `session.get`/`session.merge` pattern exactly).
  `add_authorization_acknowledgment` (insert-only), `get_latest_acknowledgment`
  (query ordered by `created_at desc`, limit 1).
- **Test**: `tests/unit/services/test_project_service.py` (or a new
  `test_database_manager.py` section if that's where direct db_manager calls
  are already tested — check existing convention) — round-trip add/get/update
  for `ProjectScope`; `add_authorization_acknowledgment` then
  `get_latest_acknowledgment` returns the most recent row when more than one
  exists.
- **Difficulty / model**: Hard — Sonnet.

**B3 — Scope validity / containment logic**
- **Changes**: New `ProjectScopeService` (`src/services/project_scope_service.py`)
  with `is_acknowledged(project_id) -> bool`: compares the current
  `ProjectScope`'s host range (via `parse_host_range`, using `ipaddress` set
  containment) and port range (numeric range containment) against the latest
  `AuthorizationAcknowledgment`'s snapshotted range. Both must be contained;
  either widening fails the check. `create_scope`, `update_scope` (persists
  the new range, no validity side-effect — validity is always computed live
  against the latest ack), `submit_acknowledgment` (snapshots the *current*
  scope's range into the new ack row).
- **Test**: `tests/unit/services/test_project_scope_service.py` — table-driven
  cases: identical range → acknowledged; narrower host range → acknowledged;
  wider host range → not acknowledged; narrower port range + wider host range
  → not acknowledged (either dimension widening fails it); no acknowledgment
  ever submitted → not acknowledged. This is the security-critical piece
  (CLAUDE.md rule 2.1 applies hard here) — verify by temporarily breaking the
  containment check and confirming the tests go red.
- **Difficulty / model**: Hardest — Sonnet, high effort. A subtly wrong
  containment check silently defeats the entire feature's purpose (an
  unacknowledged or wider scope reading as acknowledged). Give this subagent
  the spec's "Widening detection applies independently to the host dimension
  and the port dimension" line explicitly, not just the goal.

**B4 — Run-start gate**
- **Changes**: New `ScopeNotAcknowledgedException` in `utils/exceptions.py`
  (same shape as `ModelNotSelectedException`). `AgentService.start_agent`
  (`agent_service.py`, right after the existing `base_model_name` check at
  lines ~351-356) calls `ProjectScopeService.is_acknowledged(project_id)` and
  raises if false. `agent_router.py`'s `start_agent` endpoint maps the new
  exception to 400, alongside the existing `ModelNotSelectedException`
  mapping.
- **Test**: `tests/unit/routers/test_agent_router.py` — new case mirroring
  `test_start_agent_duration_not_defined_maps_to_400`'s pattern, asserting
  `ScopeNotAcknowledgedException` → 400. Plus a service-level test in
  whichever file already exercises `AgentService.start_agent`'s pre-condition
  order (check `tests/integration/api/test_agent_api.py` first — this gate
  sits in the same ordered chain as the duration/model checks already tested
  there) confirming the gate fires before any Kali container activity starts.
- **Difficulty / model**: Hard — Sonnet. Mechanical once B3 exists, but it's
  the actual enforcement point or every blocked-run acceptance criterion in
  the spec is just untested intent.

**B5 — Scope enforcement on Target creation (manual + discovery)**
- **Changes**: `target_service.py`'s `_validate_target_fields` extended to
  also check the target's `ipv4`/`ipv6` against the project's current
  `ProjectScope.host_range` and `target.ports` against
  `port_range_start/end`, raising `InvalidTargetDataException` (existing
  type) on a violation. `add_target` needs the owning project's scope loaded
  to pass through to validation (it already loads/validates `project_id`
  at line ~53).
- **Test**: `tests/unit/services/test_target_service.py` — new cases:
  adding a target whose IP falls outside the project's `ProjectScope.host_range`
  raises; a port outside `port_range_start/end` raises; an in-scope target
  with in-range ports still succeeds (regression guard against breaking the
  existing single-IP validation path).
- **Difficulty / model**: Hardest — Sonnet, high effort. This is the actual
  authorization boundary a user could otherwise bypass by typing in an
  out-of-scope host — Milestone 7's security-review explicitly calls out
  "does discovery actually stay inside the declared range," and this is the
  same boundary applied to the manual path. Get the spec's exact rule in
  front of the subagent: both host and port dimensions, both manual and
  discovery creation paths, same check.

**B6 — Discovery endpoint (`nmap -sn` sweep)**
- **Changes**: New endpoint `POST /project/{project_id}/scope/discover` in a
  new or extended router. Service calls `kali_registry.get_manager(project_id)`
  then `manager.execute("nmap -sn <host_range> ...", timeout_seconds=...)` —
  the same deterministic one-shot path `_execute_one_shot` already uses in
  `agent_tools.py`, but triggered directly from this endpoint, not as an
  agent-decided tool call. A new deterministic parser (mirrors
  `_parse_nmap_output`'s non-LLM, regex-based style) extracts the host list
  from `nmap -sn`'s "Nmap scan report for X" lines. Each discovered host is
  tagged `in_scope`/`out_of_scope` against `ProjectScope.host_range`
  (`ipaddress` containment, same logic B3 already built — reuse it, don't
  reimplement). Out-of-scope hits are logged server-side (standard logging,
  no new table).
- **Test**: `tests/unit/core/test_scope_discovery.py` (or alongside the
  existing `tests/unit/agent/test_agent_tools_helpers.py` parsing-helper
  style) — the parser extracts the right host list from a captured `nmap -sn`
  output sample; a host inside `host_range` tags `in_scope`, one outside tags
  `out_of_scope`; `_execute_one_shot`/`kali_registry.get_manager` mocked, not
  real Docker (that's `live_tools`-only, run separately if this touches real
  execution per the testing plan).
- **Difficulty / model**: Hardest — Sonnet, high effort. New Kali-integration
  surface plus the same scope-boundary correctness risk as B5 — a parsing bug
  that mis-tags a host as in-scope is the exact failure mode this whole
  milestone exists to prevent.

**B7 — CRUD routers for scope/acknowledgment**
- **Changes**: New endpoints: `PUT /project/{project_id}/scope` (update,
  returns the large-range warning flag from B1's `host_count` helper),
  `GET /project/{project_id}/scope`, `POST /project/{project_id}/acknowledgment`,
  `GET /project/{project_id}/acknowledgment/status` (returns
  `is_acknowledged`). `ProjectRequest`'s extended fields (B1) wired into
  `create_project`'s existing router handler.
- **Test**: `tests/unit/routers/test_project_router.py` — new endpoint happy
  paths plus the existing exception-mapping convention (404 project-not-found,
  400 on invalid scope input) for each.
- **Difficulty / model**: Hard — Sonnet. Templated CRUD once B2/B3 exist —
  follows `project_router.py`'s own existing settings-endpoint pattern
  closely (lines 43-153).

### Dashboard

**D1 — Shared scope-range input component**
- **Changes**: New `ScopeRangeInput.vue` (or a composable
  `useScopeRange.ts` if the logic is thin enough to not need its own
  template) — one free-text host-range field + two port-range number
  inputs, with lightweight client-side format hinting (real validation stays
  server-side per B1/B5). Used by both D2 and D3 below instead of duplicating
  the form twice (CLAUDE.md rule 4).
- **Test**: `ScopeRangeInput.spec.ts` (`@vue/test-utils`) — emits the right
  payload shape on input; shows the large-range warning text when the
  parent passes a `warning` prop (set by D2/D3 from the backend response).
- **Difficulty / model**: Hard — Sonnet.

**D2 — `ProjectDialog.vue`: scope at creation**
- **Changes**: Add D1's component to the existing creation form (around
  lines 6-14, after the name field); `momos_store.ts`'s `addProject` action
  extended with the three new fields, passed straight through to the already-
  extended `postProject` call (B1/B7's extended `ProjectRequest`). No
  acknowledgment step here — the spec only requires scope at creation, not
  ack (ack is gated at run-start, handled in D3).
- **Test**: `ProjectDialog.spec.ts` — creation is blocked (submit disabled or
  rejected) until a host range is entered; `addProject` call includes the new
  fields.
- **Difficulty / model**: Hard — Sonnet.

**D3 — `ScopeAuthorizationDialog.vue`**
- **Changes**: New dialog in `ProjectSettingsPage/` (same directory as
  `ToolsPickerDialog.vue`/`ModelPickerDialog.vue`), reusing D1 for the scope
  form and adding the acknowledgment form (name + free-text description).
  Shows current acknowledgment status (acknowledged / needs
  re-acknowledgment, from B7's status endpoint). A status badge on the
  project page (`ProjectSettingsPage.vue` or `ToolsBar.vue`, whichever
  already surfaces project-level state) opens this dialog. New store actions
  `updateProjectScope`, `submitAcknowledgment`, `getAcknowledgmentStatus`.
- **Test**: `ScopeAuthorizationDialog.spec.ts` — widening the host range and
  saving flips the displayed status to "needs re-acknowledgment"; submitting
  an acknowledgment flips it back to acknowledged; narrowing never shows the
  warning.
- **Difficulty / model**: Hard — Sonnet.

**D4 — Discovery UI**
- **Changes**: "Discover hosts" action (inside D3 or on the project page —
  settle at implementation time) calling B6's endpoint; results rendered as a
  checklist, in-scope hosts selectable, out-of-scope hosts greyed out and
  tagged with the rejection reason; confirming selected hosts calls the
  existing add-target flow (so B5's validation applies for free, no
  duplicate client-side scope logic).
- **Test**: `DiscoveryResults.spec.ts` — out-of-scope entries render
  non-selectable; confirming selections calls the add-target store action
  once per selected host; an empty discovery result renders the explicit
  empty state (per the spec's edge cases).
- **Difficulty / model**: Hard — Sonnet.

**D5 — Visual review (CLAUDE.md rule 5)**
- Not a delegated subtask — done interactively with the user once D1-D4 are
  implemented. Screenshot states: `ProjectDialog` with/without scope filled
  in; `ScopeAuthorizationDialog` acknowledged / needs-re-acknowledgment /
  large-range-warning states; discovery results with a mix of in/out-of-scope
  hosts and the empty-result state. Published as one Artifact per screen
  (dialog), per rule 5 — not batched together.

## Sequencing

1. **B1** first (schemas) — everything else reads from it.
2. **B2** (db_manager CRUD) right after B1.
3. **B3** (validity logic) depends on B1+B2 — do this before B4/B5/B6, since
   all three reuse its containment check rather than reimplementing it.
4. **B4**, **B5**, **B6** can run in parallel once B3 lands — independent
   surfaces (run-start gate, target creation, discovery) that all call into
   the same validity/containment logic.
5. **B7** (CRUD routers) depends on B2/B3 — needed before any dashboard
   subtask can hit a real endpoint.
6. **D1** can start as soon as the plan is accepted (no backend dependency —
   pure form component). **D2** and **D3** depend on D1 + B7. **D4** depends
   on D1, B6, and B5 (reuses the add-target flow).
7. **D5** (visual review) last, once D2-D4 are implemented.

Launch B4/B5/B6 together in one message once B3 is done (rule 6: "launch
independent subtasks together"). Same for D2/D3 once D1+B7 land (D4 needs B6
too, so it may lag slightly behind D2/D3).

## Open questions carried from the spec

- Exact wording/labels for `ScopeAuthorizationDialog.vue` and the status
  badge — drafted during D3, not guessed here.
- Exact large-range warning threshold/message wording — this plan assumes
  the spec's `/24` (254-host) reference point for B1's `host_count` helper,
  but the user-facing message text itself isn't settled.
- Whether `project_scheme.py`'s starting-prompt text needs new scope-specific
  wording — small, mechanical if needed; fold into B1 as a follow-up edit
  (Easy — Haiku) once the rest of the schema is settled, rather than its own
  subtask now.
