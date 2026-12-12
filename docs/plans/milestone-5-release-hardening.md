# Implementation plan — Milestone 5: Release hardening

No feature spec — this milestone is housekeeping, not product behavior, per
[docs/plans/1.0.0-release-plan.md](1.0.0-release-plan.md#milestone-5--release-hardening).
That document already records the resolved decisions and a compact subtask
table; this plan expands each item to the level of concrete detail CLAUDE.md
rule 1 asks for (exact changes, the test/verification for each, difficulty +
model) and needs its own acceptance before implementation starts, same as
every other milestone.

As of this writing, Milestones 1–4 are already implemented (`ProjectScope`/
authorization, the six new tools + tool-access control, Remote Ollama,
Foothold session pentesting — confirmed via `git log`), so Milestone 5's
docs can describe all four honestly. **Milestone 6 (report generation) is
not implemented yet.** That creates one real dependency called out below:
the three subtasks that describe end-to-end product behavior (M5.5, M5.6,
M5.12) cannot truthfully mention report generation until Milestone 6 lands,
so each gets a flagged follow-up pass rather than being written once.

## Resolved decisions (carried from the release plan, not re-litigated here)

- **License: GPL-3.0.**
- **Security reports: GitHub Security Advisories** ("Report a vulnerability"
  button) as the channel — no personal email published in the repo.
- **`docs/` tracking: un-ignore and track it**, including the new files this
  milestone adds. `.claude/` stays gitignored (harness/skill plumbing, not
  project documentation).

## Grounding — confirmed against the repo as it stands today

- **No `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` or
  `CHANGELOG.md` exist at the repo root.** M5.2/M5.3/M5.7/M5.8/M5.9 are all
  net-new files, not edits.
- **Version is declared in three independent places, already inconsistent**:
  `backend/pyproject.toml` → `version = "0.0.0"`, `dashboard/package.json` →
  `"version": "0.0.0"`, `backend/main.py`'s `custom_openapi()` →
  hardcoded `version="0.0.1"` in the `get_openapi(...)` call. M5.1 touches
  all three.
- **`.gitignore` (repo root) currently contains exactly**: `.vscode`,
  `.claude`, `docs`, `.env`. M5.4 removes only the `docs` line.
- **`docker-compose.yml`'s current shape** (4 services: `momos-backend`,
  `momos-dashboard`, `db`, `ollama`): no `restart:` on any service, no
  `healthcheck:` on any service, `momos-backend`'s `depends_on` is a plain
  list (`- db` / `- ollama`, order-only, no health condition). M5.10's scope
  is exactly: add `restart: unless-stopped` to all four, add healthchecks to
  `db` and `ollama`, change `momos-backend`'s `depends_on` to the long form
  with `condition: service_healthy`.
- **`docs/testing-plan.md`'s header literally still reads** "Status:
  **planning only** — no code written yet" despite the suite being fully
  implemented and Milestones 1–4 already shipped. M5.11 is a real stale-doc
  fix, not a hypothetical one.
- **No git tags exist yet** — Milestone 8 will be the repo's first tag.
- **Relevant existing structure** these docs need to describe accurately:
  agent roles live in `backend/src/core/agent/roles/agents/`
  (`orchestrator_agent.py`, `scouting_agent.py`, `pentesting_agent.py`,
  `reporting_agent.py`, `foothold_scouting_agent.py`,
  `foothold_pentesting_agent.py`); Kali sandboxing lives in
  `backend/src/core/kali_integration/` (`kali_manager.py`,
  `kali_session.py`, `kali_registry.py`, `kali_user.py`) plus
  `services/kali_service.py` and `routers/kali_router.py`; tool-groups/
  tool-access live in `agent_tools/` + `tool_groups.py` +
  `orchestrator_tools.py`; the Connection settings tab is
  `dashboard/src/components/Settings/ConnectionSettings.vue`.

## Subtasks

**M5.1 — Version bump**
- **Changes**: `backend/pyproject.toml`'s `version = "0.0.0"` →
  `"1.0.0"`; `dashboard/package.json`'s `"version": "0.0.0"` → `"1.0.0"`;
  `backend/main.py`'s `custom_openapi()` call → `version="1.0.0"`. No other
  occurrence of a version string exists in either package file.
- **Test**: N/A — mechanical; verified by grep (`grep -rn '"0\.0\.0"\|0\.0\.1'`
  in both package roots returns nothing after the change).
- **Difficulty / model**: Easy — Haiku.
- **Sequencing note**: lands **last**, immediately before Milestone 7/8, per
  the release plan — bumping it early just leaves it stale through the rest
  of this milestone's own work.

**M5.2 — `LICENSE`**
- **Changes**: New root `LICENSE` file — full, unmodified GPL-3.0 text, with
  the standard "how to apply" header block filled in: program name "Momos",
  copyright line `Copyright (C) 2026 MainSkown`.
- **Test**: N/A — verified by diffing against the canonical GPL-3.0 text
  (gnu.org) to confirm no accidental modification.
- **Difficulty / model**: Easy — Haiku.

**M5.3 — `CHANGELOG.md`**
- **Changes**: New root `CHANGELOG.md`, [Keep a Changelog](https://keepachangelog.com)-
  style, one `## [1.0.0]` section grouping the ~290 commits in `git log`
  into the milestones that actually shipped them (Project scope &
  authorization; New pentest tools & tool-access control; Remote Ollama
  connection; Foothold session pentesting; this release-hardening pass),
  not a raw commit list. Source it from `git log --oneline` plus the
  existing milestone feature specs under `docs/features/`, not from memory.
- **Test**: N/A — mechanical, reviewed by the user before tagging (the
  release plan already calls this out explicitly).
- **Difficulty / model**: Easy — Haiku, but brief the subagent with the list
  of shipped milestones and their spec filenames so it groups by feature
  instead of guessing category boundaries from commit messages alone.

**M5.4 — Untrack `docs` in `.gitignore`**
- **Changes**: Remove the `docs` line from the root `.gitignore` (leaving
  `.vscode`, `.claude`, `.env`). `git add` the now-visible
  `docs/features/`, `docs/plans/` (including this file and M5.5/M5.6 below
  once they exist), `docs/testing-plan.md`, `docs/testing-crawler-reports/`.
  `docs/history/` is also currently untracked under the same ignore rule —
  confirm with the user whether it belongs in version control or is
  personal/local output before adding it blindly (flagged as an open
  question below, not decided here).
- **Test**: N/A — verified by `git status` showing every intended path
  tracked and nothing unintended swept in.
- **Difficulty / model**: Easy — Haiku.
- **Sequencing note**: do this **first** among the docs-related subtasks
  (M5.4 → M5.5/M5.6/M5.11) so each new doc is tracked the moment it's
  written instead of needing a second `git add` pass.

**M5.5 — `docs/architecture.md`**
- **Changes**: New file — a public-reader walkthrough of how Momos actually
  works, self-contained (can't point at the gitignored `.claude/CLAUDE.md`).
  Must cover, grounded in the real modules named above rather than
  restated from the feature specs alone:
  - The agent roles and their handoffs: orchestrator dispatches to
    scouting/pentesting (and, since Milestone 4, foothold scouting/
    foothold pentesting) via `dispatch_pentest_batch`, each reports back
    through `report_outcome`, reporting writes up confirmed vulnerabilities.
  - Kali-container sandboxing: one disposable container per run via
    `kali_manager.py`, how a session/terminal is scoped (`kali_session.py`),
    the user/registry model (`kali_user.py`/`kali_registry.py`).
  - The attack-vector lifecycle: candidate → dispatched → tested/outcome →
    (optionally) new follow-up vectors proposed by a lead agent.
  - The tool-groups/tool-access model: project-level `enabled_tools` as the
    ceiling, per-vector `extra_tool_groups` as the only expansion path
    (`request_tool_access`, always human-approved).
  - The project-scope/authorization gate: `ProjectScope` +
    `AuthorizationAcknowledgment`, the nmap ping-sweep discovery step, and
    why a host outside scope is rejected rather than silently admitted.
  - The foothold-session model: what a `Foothold` is, how it differs from
    the main run's Kali sandbox, and the `allow_foothold_pentesting`
    project-setting gate.
  - **Does not yet cover report generation** (Milestone 6 isn't built) —
    flagged explicitly as a stub/TODO inside the doc rather than guessed.
- **Test**: N/A — doc, reviewed by the user.
- **Difficulty / model**: Hard — Sonnet (needs to synthesize the real
  architecture across several modules accurately, not just restate file/
  class names).
- **Follow-up**: a short addendum section once Milestone 6 lands, covering
  report generation's place in the architecture — tracked as a known gap,
  not silently skipped.

**M5.6 — `docs/user_guide.md`**
- **Changes**: New file — an end-user walkthrough, task-oriented (one
  subsection per task, not a feature-by-feature dump): creating a project
  and its scope, acknowledging authorization, choosing a pipeline mode and
  models (including pointing a Remote Ollama connection via the Connection
  settings tab), running an agent, approving interrupts, reviewing/editing
  vulnerabilities, reading history, enabling foothold pentesting (and what
  the off-by-default setting means in practice). **Does not yet cover
  generating a report** — same Milestone 6 gap as M5.5, flagged the same
  way.
- **Test**: N/A — doc, reviewed by the user.
- **Difficulty / model**: Hard — Sonnet.
- **Follow-up**: a "Generating a report" subsection once Milestone 6 lands.

**M5.7 — `CONTRIBUTING.md`**
- **Changes**: New root file — dev environment setup (link to README's
  existing Development section rather than duplicating the
  `docker-compose.dev.yml` instructions), the PR/branch workflow, and this
  repo's engineering expectations restated in public-facing form since
  `.claude/CLAUDE.md` itself isn't shipped: plan-first for non-trivial
  changes, tests written before the implementation that passes them,
  self-documenting code (comment the *why*, not the *what*), no duplicated
  logic. Must **restate the substance**, not copy CLAUDE.md's internal
  framing (model-tier delegation, Artifact-based visual review workflow are
  internal tooling details that don't belong in a public contributor doc —
  the public version is "non-trivial changes get a short written plan
  first" and "UI changes get visually verified before merge", not the
  mechanics of how Claude Code does either).
- **Test**: N/A — doc, reviewed by the user.
- **Difficulty / model**: Hard — Sonnet (the judgment call of what to keep
  public vs. what's internal-only tooling detail is the actual difficulty
  here, not the prose itself).

**M5.8 — `SECURITY.md`**
- **Changes**: New root file. Points at GitHub Security Advisories' "Report
  a vulnerability" button as the sole channel (confirm the repo has it
  enabled under Settings → Security before publishing this doc — flagged
  below, since this doc being live and the feature actually being on are
  two different things). Explicitly distinguishes **a vulnerability in
  Momos itself** (the only thing this file is for) from **a finding Momos
  helps a user discover on their own authorized target** (not a Momos
  vulnerability report — that's just normal product output). Reiterates
  the README's authorized-use-only legal notice in brief.
- **Test**: N/A.
- **Difficulty / model**: Easy — Haiku.

**M5.9 — `CODE_OF_CONDUCT.md`**
- **Changes**: New root file — the standard Contributor Covenant 2.1 text,
  with the enforcement-contact line pointed at the same channel as
  `SECURITY.md` (GitHub, not a personal email) for consistency.
- **Test**: N/A — mechanical; verified by diffing against the canonical
  Contributor Covenant text.
- **Difficulty / model**: Easy — Haiku.

**M5.10 — `docker-compose.yml` hardening**
- **Changes**: Add `restart: unless-stopped` to all four services
  (`momos-backend`, `momos-dashboard`, `db`, `ollama`). Add a `healthcheck:`
  to `db` (`pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}`) and to
  `ollama` (an HTTP probe against its own `/` or `/api/tags` endpoint — no
  `curl`/`wget` in the base `ollama/ollama` image, so this needs either a
  `CMD-SHELL` using whatever's actually present in that image, confirmed by
  inspection, not assumed). Change `momos-backend`'s `depends_on` from the
  short list form to the long form with `condition: service_healthy` for
  both `db` and `ollama`. `momos-dashboard` keeps no `depends_on` change
  (it talks to the backend via its own nginx proxy at runtime, not at
  container-start time).
- **Test / verification** (via the `run` skill, since this is
  infrastructure, not application code with a unit-testable surface):
  `sudo docker compose up` from a cold start (`docker compose down -v`
  first to clear volumes) brings all four containers to healthy/running
  state, with `momos-backend` observably waiting for `db`+`ollama`'s
  healthchecks before it starts (not just starting immediately in
  parallel). A manually `docker stop momos-db` while the stack is up
  results in it restarting automatically (`restart: unless-stopped`) and
  returning to healthy.
- **Difficulty / model**: Hard — Sonnet (Docker/compose healthcheck
  semantics; a wrong probe command either never reports healthy — stack
  never starts — or always reports healthy — the exact failure mode this
  subtask exists to prevent).

**M5.11 — Fix `docs/testing-plan.md`'s stale header**
- **Changes**: Replace the "Status: **planning only** — no code written
  yet" line with an accurate current-state line (suite implemented, in CI,
  covers Milestones 1–4; link to how to run it rather than re-describing
  `pytest`/`vitest` invocation already covered elsewhere). Leave the rest
  of the document (goals, test-tier strategy) as-is — it's still accurate,
  only the header line is stale.
- **Test**: N/A — doc edit.
- **Difficulty / model**: Easy — Haiku.

**M5.12 — README pass**
- **Changes**: Update `README.md` to mention: project scope + authorization
  (required before a run starts), the Connection settings tab (Remote
  Ollama), per-attack-vector tool-access control, foothold session
  pentesting and its off-by-default `allow_foothold_pentesting` setting.
  Link out to the new `CONTRIBUTING.md`/`SECURITY.md`/
  `docs/user_guide.md`/`docs/architecture.md`. Note the web pentesting
  agent as a planned post-1.0 feature (not implemented, has a spec only).
  **Must not** mention PDF report generation as a current feature until
  Milestone 6 actually ships it.
- **Test**: N/A — doc edit, reviewed by the user.
- **Difficulty / model**: Easy — Haiku.
- **Sequencing note**: do this pass **after** M5.5, M5.6, M5.8, M5.9 exist
  (it links to all four) — not strictly after M5.1–M5.4/M5.10/M5.11, which
  it doesn't reference. A second short pass is needed once Milestone 6
  ships, to add the report-generation mention this version deliberately
  omits.

## Sequencing

1. **M5.4** first (untrack `docs/` in `.gitignore`) — every subsequent docs
   subtask should land already-tracked.
2. **M5.2, M5.3, M5.8, M5.9, M5.11** can run in parallel with each other and
   with M5.5/M5.6/M5.7/M5.10 — independent files, no shared state.
3. **M5.5, M5.6** can run in parallel with each other (independent new
   files) and with everything except M5.12, which depends on them.
4. **M5.7** independent of everything else — can run any time after M5.4.
5. **M5.10** independent of the docs work entirely — can run any time.
6. **M5.12** after M5.5, M5.6, M5.8, M5.9 (it links to all four).
7. **M5.1** last, immediately before Milestone 7 starts — per the release
   plan, bumping the version earlier just leaves it stale through the rest
   of this milestone.
8. A **follow-up pass on M5.5, M5.6 and M5.12** once Milestone 6 (report
   generation) ships — tracked here so it isn't forgotten, not scheduled
   as part of this plan's own completion.

Launch M5.2/M5.3/M5.8/M5.9/M5.11 together in one message once M5.4 lands
(rule 6). Launch M5.5/M5.6/M5.7/M5.10 alongside that same batch — all are
independent of the first group and of each other. M5.12 follows once
M5.5/M5.6/M5.8/M5.9 are in. M5.1 closes out the milestone.

## Open questions

- **`docs/history/`** — also currently caught by the blanket `docs`
  `.gitignore` entry M5.4 removes. Unlike `features/`/`plans/`/
  `testing-plan.md`/`testing-crawler-reports/` (all explicitly named in the
  release plan as "track these"), `history/` wasn't named — confirm with
  the user whether it's project documentation (track it) or personal/local
  working output (leave it gitignored by re-adding a more specific
  `docs/history` line instead of the blanket `docs` one) before M5.4 runs.
- **GitHub Security Advisories must actually be enabled** on the repo
  (Settings → Security → "Report a vulnerability") before M5.8's `SECURITY.md`
  goes live pointing at it — a repo setting outside this codebase, to be
  confirmed/enabled by the user directly, not something a subagent can do.
- **Ollama healthcheck probe command** (M5.10) — needs a quick check of
  what's actually present inside the `ollama/ollama:latest` image (no
  `curl`/`wget` by default in many minimal images) rather than assuming one;
  resolved during M5.10's implementation, not guessed here.
- **M5.5/M5.6/M5.12's Milestone-6 follow-up** — not scoped with its own
  subtask/test here since Milestone 6 doesn't exist yet; tracked as a
  known follow-up (see Sequencing item 8) to pick up once that milestone's
  own plan is written and implemented.
