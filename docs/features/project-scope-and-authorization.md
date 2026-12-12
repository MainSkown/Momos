# Project scope & authorization

## Summary
Today a project's "scope" is implicit — one `Target` row is one manually-entered
host, and authorization to test anything is a static legal notice in the README,
not something the app records or checks. This feature introduces a `ProjectScope`
(a host range — single IP, CIDR block, or host list — plus a port range) that acts
as the authorized boundary for a project, and a stored `AuthorizationAcknowledgment`
tied to that scope. A run cannot start until the current scope is acknowledged;
widening the scope invalidates the existing acknowledgment (narrowing doesn't). A
deterministic, non-LLM `nmap -sn` discovery sweep proposes hosts from inside the
declared scope for the user to turn into `Target` rows; a host outside scope is
rejected and surfaced as such, never silently added.

## Goals
- Make "what am I authorized to test" an explicit, stored, enforced boundary
  instead of an implicit one-target-at-a-time habit.
- Block any agent run from starting against a scope that hasn't been
  acknowledged, and force re-acknowledgment whenever that boundary widens.
- Let discovery (`nmap -sn`) propose in-scope hosts as `Target` candidates
  without ever letting an out-of-scope host become a `Target`.
- Keep single-host usage (today's dominant case) just as simple as it is now.

## Non-goals
- No user-auth/account system — the acknowledgment's "who" field is a
  self-reported free-text name, not a verified identity.
- No re-test/regression tracking across scope changes (deferred, see the 1.0.0
  release plan's "Deferred to post-1.0" section).
- No hard cap on range size — a large range only produces a warning, never a
  block.
- Discovery results are not persisted as their own table; they're a live,
  synchronous response the user acts on immediately.

## Changes

### Backend / API
- [ ] New `ProjectScope` model, 1:1 with `Project` (`project_id` FK/PK), created
      mandatorily at project-creation time. Fields: `host_range` (free-text,
      validated via `ipaddress` — single IP, CIDR, or comma-separated host
      list, IPv4 and IPv6), `port_range_start`, `port_range_end`.
- [ ] New `AuthorizationAcknowledgment` model: `id`, `project_id` FK,
      `acknowledged_by` (free-text name), `description` (free-text engagement/
      authorization description), `acknowledged_host_range`,
      `acknowledged_port_range_start/end` (a snapshot of the scope at ack time,
      not a live reference), `created_at`. Immutable — each new acknowledgment
      is a new row; the latest row is authoritative.
- [ ] Validity check (service function, e.g. `ProjectScopeService.is_acknowledged`):
      current `ProjectScope`'s host range and port range must both be
      contained in (⊆) the latest `AuthorizationAcknowledgment`'s snapshotted
      range. Containment uses `ipaddress` set comparison for hosts and numeric
      range comparison for ports. Widening either dimension → not acknowledged.
      Narrowing either or both → still acknowledged.
- [ ] Gate in `AgentService.start_agent` (`agent_service.py`, same tier as the
      existing duration/model checks around lines 335-356): raise a new
      exception (e.g. `ScopeNotAcknowledgedException`, mapped to a 400 in
      `agent_router.py` alongside `DurationNotDefinedInTarget`/
      `ModelNotSelectedException`) if `is_acknowledged` is false.
- [ ] `target_service.add_target` validates the target's IP against
      `ProjectScope.host_range` and `target.ports` against
      `ProjectScope.port_range_start/end`, in addition to the existing
      single-address validation. Rejected → 400, same error style as today's
      field validation.
- [ ] New discovery endpoint (e.g. `POST /project/{project_id}/scope/discover`):
      runs `nmap -sn` against `ProjectScope.host_range` via
      `kali_manager.execute()` (the deterministic one-shot path, not an agent
      tool), parses the host list deterministically (mirrors
      `_parse_nmap_output`'s non-LLM parsing style), and returns each
      discovered host tagged `in_scope` or `out_of_scope`. Out-of-scope hits
      are logged server-side. Synchronous — no new table, no background job.
- [ ] New endpoints for creating/updating `ProjectScope` and submitting an
      `AuthorizationAcknowledgment` on a project.
- [ ] Large-range warning: if `host_range` resolves to more than 254 addresses
      (a `/24`), the scope-save response includes a warning flag/message; this
      does not block the save.

### Data / configuration
- [ ] Migration adding `project_scope` and `authorization_acknowledgment`
      tables. No backfill for existing projects/data — pre-1.0.0, single
      operator, existing projects can be deleted and recreated under the new
      flow.
- [ ] `project_scheme.py`'s starting prompts (`orchestrator_starting_prompt`,
      `scouting_starting_prompt`, etc.) get their existing "Target Scope"
      sections updated to reference the new `ProjectScope` boundary where
      relevant wording is drafted at implementation time (flagged as an open
      question in the release plan already).

### UI / frontend
- [ ] New `ScopeAuthorizationDialog.vue` (same directory/pattern as
      `ToolsPickerDialog.vue`/`ModelPickerDialog.vue`), holding both the scope
      form (host range field, port range fields) and the acknowledgment form
      (name, description). Opened from a prominent "Scope & Authorization"
      control on the project page.
- [ ] A badge/indicator on the project page showing acknowledgment status
      (acknowledged / needs re-acknowledgment), visible outside the dialog.
- [ ] A "Discover hosts" action (in the dialog or on the project page) that
      calls the discovery endpoint and renders results as a checklist:
      in-scope hosts selectable and added via the normal add-target flow on
      confirm; out-of-scope hosts shown greyed-out/tagged with the rejection
      reason, not selectable.
- [ ] Project-creation flow requires setting an initial scope (defaulting to
      single-host mode, matching today's simplest case) before the project can
      be created.

## Behavior details
- Single-host mode is the same shape as today: `host_range` is exactly one
  address. A project in single-host mode effectively allows exactly one
  `Target` to pass the scope check, same as the de facto behavior today.
- The host-range field accepts one of: a single IPv4/IPv6 address, a CIDR
  block, or a comma-separated list of addresses — parsed server-side with
  `ipaddress.ip_network`/per-address validation. One field, one code path, no
  separate mode selector in the UI.
- Discovery is re-triggerable on demand at any time (not just once at
  scope-creation), so the user can re-sweep if the network changes.
- Rejected discovery hosts are shown in the same results list as proposals,
  not hidden — tagged out-of-scope with the reason — and also written to the
  backend log for audit purposes.
- Widening detection applies independently to the host dimension and the port
  dimension; a widen on either one invalidates the acknowledgment, even if the
  other dimension stayed the same or narrowed.
- The acknowledgment's `acknowledged_by` field is free text the user types in
  — there's no account system to pull a real identity from.

## Edge cases
- Scope is widened after a run has already started → the in-flight run is not
  affected (the gate is checked only at start); the next run attempt is
  blocked until re-acknowledged.
- Discovery sweep against a very large range (e.g. no CIDR narrower than /16
  entered) → sweep still runs (no hard cap), user sees the large-range warning
  on scope save, not on discovery itself.
- A manually-entered Target IP that falls outside the current scope → rejected
  at `add_target` with a 400, same as any other invalid field today.
- Scope is narrowed to exclude an existing `Target` row → the existing
  `Target` is not retroactively deleted or blocked; only new `Target` creation
  and new runs are checked against the current scope. (No existing data
  cleanup is in scope for this feature.)
- Discovery finds zero hosts → results list shows an explicit empty state, not
  a silent no-op.

## Acceptance criteria
- When a project is created, the user must set an initial scope before the
  project exists.
- When a run is started against a project whose current scope has no valid
  acknowledgment, the start request fails with a clear error and no agent
  run/container activity begins.
- When the scope is edited to a wider host or port range than the last
  acknowledgment covered, the project's acknowledgment status flips to "needs
  re-acknowledgment" and run-start is blocked again until a new acknowledgment
  is submitted.
- When the scope is edited to a narrower range, the existing acknowledgment
  remains valid and run-start is not blocked.
- When "Discover hosts" is run, every returned host is tagged in-scope or
  out-of-scope; only in-scope hosts can be added as `Target` rows from that
  list.
- When a manual Target IP or port falls outside the current `ProjectScope`,
  creation fails with a 400.

## Decisions
- **One free-text scope field, not a mode selector** — simpler UI, one
  validation path, reuses `ipaddress` the same way `target_service.py`
  already does for single addresses.
- **No hard cap on range size, warning only** — trusts the user's judgment on
  their own authorized engagement size; a cap would block a legitimately
  authorized larger range.
- **Discovery is on-demand/re-triggerable, not a one-time step** — networks
  change between scope creation and run time.
- **Discovery results are not persisted** — a live, synchronous round trip
  into the existing add-target flow avoids a new table and keeps discovered
  hosts from going stale.
- **Port range is an enforced ceiling on `Target.ports`, not informational** —
  otherwise `ProjectScope` wouldn't actually constrain anything.
- **Manual Target creation is scope-checked too, not just discovery** —
  otherwise the scope boundary is trivially bypassable by typing in an
  out-of-scope host.
- **No "who" account field, just free text** — there's no auth system in this
  app; a verified identity field would be fiction.
- **No migration/backfill for existing projects** — pre-1.0.0, single
  operator; existing projects can be deleted and recreated under the new
  mandatory-scope flow.
- **Widening = not a subset, checked per-dimension (hosts, ports)** — precise
  containment check via `ipaddress` set comparison and numeric range
  comparison, rather than "any edit invalidates."

## Open questions
- Exact wording/labels for `ScopeAuthorizationDialog.vue` and the badge/status
  indicator — drafted at implementation time, not guessed here.
- Exact large-range warning threshold and message wording (this spec assumes
  the `/24` (254-host) boundary already used as the "sane default" reference
  point in the release plan, but the wording itself isn't settled).
- Whether `project_scheme.py`'s starting-prompt text needs new scope-specific
  wording beyond the existing "Target Scope" sections, or whether those
  sections already say enough — to be judged against the actual prompt text
  during implementation.

## Relevant code
- `backend/src/schemas/project_scheme.py` — `Project`, `ProjectSettings`,
  starting prompts, `project_settings_factory`.
- `backend/src/schemas/target_scheme.py` — `Target`, `AgentTargetScope`.
- `backend/src/services/target_service.py` — `_validate_target_fields`,
  `add_target` (where host/port scope enforcement plugs in).
- `backend/src/routers/target_router.py` — manual target-creation endpoint.
- `backend/src/services/agent_service.py` — `start_agent` (lines ~309-374;
  where the acknowledgment gate plugs in, alongside the existing duration/
  model checks).
- `backend/src/routers/agent_router.py` — exception-to-HTTP mapping for
  `DurationNotDefinedInTarget`/`ModelNotSelectedException`, pattern to follow
  for the new `ScopeNotAcknowledgedException`.
- `backend/src/core/kali_integration/kali_manager.py` — `execute()`, the
  deterministic one-shot exec path for the `nmap -sn` sweep.
- `backend/src/core/agent/agent_tools.py` — `nmap_scan` tool (lines ~1799-1874)
  and `_parse_nmap_output`/`_summarize_nmap_entries`, the parsing style to
  mirror for discovery.
- `dashboard/src/components/ProjectSettingsPage/ProjectSettingsPage.vue` —
  existing settings-card/dialog patterns; `ToolsPickerDialog.vue`,
  `ModelPickerDialog.vue` as the dialog precedent for
  `ScopeAuthorizationDialog.vue`.
