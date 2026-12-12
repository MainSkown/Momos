# Report generation

## Summary

Turns the `Vulnerability` data Momos already collects (CVSS v4 vector/score,
proof-of-concept, affected target) into a downloadable PDF deliverable, at
two granularities: per-target (one host's findings) and per-project (a
rollup across every target in the engagement, with an LLM-written executive
summary). Reports are always rendered fresh from current data — nothing is
cached or stored.

## Goals

- Give the user a real deliverable to hand to a client or keep as a record,
  instead of only a dashboard view of findings.
- Produce a report that reads like a real pentest report: scope/
  authorization context, organized findings, severity at a glance.
- Reuse existing data (`Vulnerability`, `Target`, `ProjectScope`,
  `AuthorizationAcknowledgment`) and existing logic (`severity_label()`)
  rather than introducing new tracked state.

## Non-goals

- No emailing, publishing, or external distribution — download only.
- No cached/stored report history — every generation is a fresh render from
  current `Vulnerability` rows; nothing is retrievable later from History.
- No report branding/logo, custom templates, or per-report customization.
- No schema changes.

## Changes

### UI / frontend

- [ ] ~~Add a "Generate Report" icon button to each target row in
  `Targets.vue`~~ — reverted after implementation: the Targets overview row
  does not get a report button. The per-target `GET /target/{id}/report`
  endpoint still exists and still works; there is just no dedicated
  dashboard entry point for it in this milestone.
- [ ] Add a "Generate Report" button to
  `dashboard/src/components/Vulnerabilities/Vulnerabilities.vue` (the
  project-wide tab), downloading the per-project rollup PDF. Disabled while
  any target in the project is busy.
- [ ] New browser-download trigger: fetch the PDF as a `Blob`, create an
  object URL, and trigger an `<a>` click to save it — no existing pattern
  in the dashboard to reuse, this is new infrastructure.

### Backend / API

- [ ] New endpoint `GET /api/targets/{target_id}/report` — renders and
  returns that target's PDF (`application/pdf`,
  `Content-Disposition: attachment; filename="{target_name}-report-{YYYY-MM-DD}.pdf"`).
- [ ] New endpoint `GET /api/projects/{project_id}/report` — renders and
  returns the project rollup PDF, same `Content-Disposition` pattern using
  the project's name.
- [ ] New report-rendering service/module: builds a Jinja2 HTML template
  from target/vulnerability/authorization data, renders it to PDF via
  WeasyPrint. One base template with a reusable "target section" partial —
  used standalone for the per-target report, and repeated once per target
  (grouped, severity-sorted within each group) for the per-project rollup.
- [ ] Add `weasyprint` and `jinja2` to `backend/pyproject.toml` (confirm
  `jinja2` isn't already pulled in transitively before adding it
  explicitly).
- [ ] New one-shot LLM call (plain prompt/response — no agent role, no
  tools, no LangGraph node) that takes the project's aggregated vulnerability
  list and severity counts and returns a short narrative executive summary.
  Uses the project's configured reporting-role model (same model the
  existing `reporting_agent` uses).
- [ ] Skip the executive-summary LLM call entirely when the project has zero
  vulnerabilities across all targets — use a fixed sentence ("No
  vulnerabilities were found during this engagement.") instead of invoking
  the model.
- [ ] If the executive-summary LLM call fails or times out, the whole
  `GET /api/projects/{project_id}/report` request fails with an error
  response (no partial/fallback report).
- [ ] Severity bucketing and color-coding reuse the existing
  `severity_label()` (`backend/src/schemas/vulnerability_scheme.py`) — no
  new severity logic.

### Other

- None.

## Behavior details

**Per-target report contents**, in order:
1. Target metadata header: name, ipv4, ipv6, ports, description.
2. Vulnerability list, sorted by severity descending (Critical → High →
   Medium → Low → informational). Each entry shows: name, severity badge,
   CVSS v4 vector + numeric score, proof-of-concept (full text), and the
   denormalized `found_by_model` / `created_at` metadata.
3. If the target has zero vulnerabilities, the list is replaced with "No
   vulnerabilities were found for this target."

**Per-project report contents**, in order:
1. Authorization/scope cover section, from the project's latest
   `AuthorizationAcknowledgment`: acknowledged host range, port range,
   `acknowledged_by`, free-text description, and the acknowledgment's
   `created_at` date.
2. Executive summary: a severity-counts table (counts per band across all
   targets) plus the LLM-written narrative (or the fixed no-findings
   sentence — see above).
3. One section per target, in the same layout as the per-target report
   (target metadata header + its severity-sorted vulnerability list),
   grouped by target.

**Filenames**: `{name}-report-{YYYY-MM-DD}.pdf`, where `{name}` is the
target's or project's name and the date is the generation date (UTC or
server-local, implementer's choice — not a product decision).

**Styling**: plain, readable typography; findings colored/badged by the
existing severity bands; no logo or custom branding.

## Edge cases

- Zero vulnerabilities on a target → PDF still generated, with a "no
  findings" statement in place of the list (see Behavior details).
- Zero vulnerabilities across the whole project → per-project PDF still
  generated; executive summary is the fixed no-findings sentence, no LLM
  call made.
- Target/project is mid-run (`isTargetBusy`) → the Generate Report button is
  disabled; the endpoints themselves are not separately guarded against
  being hit directly, since the UI is the only client today.
- No `AuthorizationAcknowledgment` exists yet for the project → shouldn't
  be reachable in practice since Milestone 1 gates run-start on an
  acknowledgment existing; not specifically handled here.
- Executive-summary LLM call fails/times out → the whole per-project report
  request fails with an error; the user can retry.

## Acceptance criteria

- From a target's row in the Overview tab, clicking "Generate Report"
  downloads a PDF containing that target's metadata and its vulnerabilities
  sorted by severity, or a "no findings" statement if it has none.
- From the project-wide Vulnerabilities tab, clicking "Generate Report"
  downloads a PDF containing the authorization/scope cover section, an
  executive summary (severity counts + narrative, or the fixed sentence if
  there are no findings project-wide), and one section per target with that
  target's findings.
- The Generate Report button is disabled while the relevant target (or, for
  the project-level button, any target in the project) is busy.
- Regenerating a report immediately after editing/adding a vulnerability
  reflects the change — nothing is served from a stale cache.
- If the executive-summary LLM call fails, the per-project report request
  returns an error instead of a partial PDF.

## Decisions

- **Always regenerate, no caching/history** — simplest, no schema change,
  and a report can never go stale relative to the live `Vulnerability`
  table. Decided over adding a `Report` table for later re-download from
  History.
- **Plain styling, no branding** — fastest to build, nothing to design;
  explicitly chosen over a Momos-branded template.
- **Still generate a "no findings" PDF** rather than disabling the button —
  a clean engagement is still a deliverable worth having in hand.
- **Executive summary is a plain one-shot LLM call**, not a new agent role —
  it needs no tools, just text generation over an already-aggregated list;
  a full LangGraph node would be unnecessary ceremony.
- **Executive-summary model = the project's configured reporting-role
  model** — reuses the existing per-role model setting rather than adding a
  new one.
- **Authorization/scope info included** as a cover section — gives the PDF
  standing as a formal deliverable, and the data already exists from
  Milestone 1.
- **Per-project rollup groups by target, severity-sorted within each** —
  mirrors how a real engagement report reads (one section per host), and
  reuses the per-target report's own layout as a repeated partial.
- **LLM failure fails the whole report** — simple and honest; no silent
  fallback summary.
- **Single entry point: the project-level button only.** Originally both
  granularities got their own dashboard button; after seeing it implemented,
  the per-target row button in `Targets.vue` was dropped as UI clutter — the
  per-target report is still generated by the same backend endpoint, just
  not surfaced as its own button there. The project-level button remains,
  disabled while any target in the project is busy.
- **Filenames include the generation date** — avoids silent overwrite/`(1)`
  collisions on repeat downloads.

## Open questions

- None outstanding — all open questions flagged in
  `docs/plans/1.0.0-release-plan.md` (template/branding, caching) were
  resolved during this session.

## Relevant code

- `backend/src/schemas/vulnerability_scheme.py` — `Vulnerability`,
  `ResponseVulnerability`, `severity_label()`, `_SEVERITY_BANDS`.
- `backend/src/schemas/target_scheme.py` — `Target` fields/relationships.
- `backend/src/schemas/project_scheme.py` — `Project`, `ProjectScope`,
  `AuthorizationAcknowledgment`, `reporting_starting_prompt` (pattern
  reference for the executive-summary prompt).
- `backend/src/core/agent/roles/agents/reporting_agent.py` and
  `backend/src/core/agent/agent_tools/category/admin_tools.py:325-389` —
  existing single-finding write-up pattern; the new executive-summary call
  is simpler (no tools) but can borrow prompt-construction conventions from
  here.
- `dashboard/src/components/OverviewPage/Targets.vue` — per-row action
  button pattern (`AgentRunButton`, settings gear, delete) and
  `isTargetBusy(t)` to extend for the new button.
- `dashboard/src/components/Vulnerabilities/Vulnerabilities.vue` and
  `VulnerabilityCard.vue` — project-wide aggregated vulnerability view,
  where the per-project button belongs.
- No existing PDF/templating (`weasyprint`, `jinja2`) or file-download
  (`FileResponse`, `Blob`/`a.click()`) code exists anywhere in the repo —
  confirmed absent on both backend and dashboard sides; this feature
  introduces that infrastructure from scratch.
