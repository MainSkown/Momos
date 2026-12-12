# Implementation plan — Milestone 6: Report generation

Spec: [docs/features/report-generation.md](../features/report-generation.md).
This plan breaks that spec into subtasks per CLAUDE.md rule 1, each with its
test (rule 2) and difficulty/model assignment (rule 6). Per rule 1 this plan
needs user acceptance before any implementation subtask starts.

## Scope note — design decisions this plan adds beyond the spec's literal text

1. **Rendering is split into a pure template layer and a data-assembly
   service layer**, not one `ReportService` that both queries the DB and
   touches Jinja2/WeasyPrint. `backend/src/core/report_rendering.py` is pure
   functions of plain dicts (`render_target_report`, `render_project_report`,
   `html_to_pdf`) — no DB access, trivially unit-testable without mocking
   anything. `backend/src/services/report_service.py` (the usual
   `*Service` static-method pattern every other service in `src/services/`
   already follows) does the `db_manager` calls and hands assembled context
   dicts to the rendering layer. Mirrors how `scope_parsing.py` (pure) is
   kept separate from `project_scope_service.py` (DB-aware) today.
2. **Severity sort is a one-line `sorted(..., key=lambda v: v.cvss4_score,
   reverse=True)`**, not a new helper function. `severity_label()` is
   already monotonic in `cvss4_score` (see `_SEVERITY_BANDS`), so sorting by
   the raw score gives severity order for free — no second place to define
   "severity order" and risk drifting from the existing bands (rule 4).
3. **The executive-summary LLM call is a plain `ChatOllama.ainvoke()`**, not
   an agent — confirmed in the spec. It lives in its own module,
   `backend/src/core/executive_summary.py`, so `report_service.py` stays
   focused on orchestration and this stays independently testable with the
   LLM call itself mocked at the `ChatOllama` boundary (the legitimate kind
   of mock — the thing under test here is prompt construction and error
   handling, not Ollama).
4. **An unset `reporting_model_name` reuses the existing
   `ModelNotSelectedException`** (`src/utils/exceptions.py`, already raised
   by `agent_service.py` and mapped to HTTP 400 in `agent_router.py`) rather
   than inventing a new exception for the same concept — rule 4. A genuine
   call failure (timeout, connection error) gets a new
   `ExecutiveSummaryGenerationException`, mapped to 502.
5. **The dashboard calls the new endpoints with a plain `fetch`, not the
   generated `@hey-api/openapi-ts` SDK.** That generated client assumes a
   JSON response; these endpoints return raw PDF bytes. A small shared
   `downloadFile(url, filename)` utility (new `dashboard/src/utils/
   download.ts`) does the `fetch` → `Blob` → object URL → anchor-click
   dance once, used by both new buttons — there is no existing
   file-download pattern anywhere in the dashboard to extend instead.
   `yarn api:sync` is still run after the backend endpoints land, for the
   same reason every other backend change regenerates the client: so the
   OpenAPI schema and the checked-in client never drift apart, even though
   this particular pair of operations isn't called through it.
6. **WeasyPrint needs native system libraries the current
   `python:3.12-slim`-based `backend/Dockerfile` doesn't install**
   (`libpango`, `libcairo`, `libgdk-pixbuf`, etc. — pure-Python `pip install
   weasyprint` succeeds, but `import weasyprint` fails at runtime without
   them). This is a real infra gap the spec's "pure-Python, no headless
   browser" framing doesn't mention, so it gets its own subtask (B0) rather
   than being discovered mid-implementation.

## Assumptions carried over from the spec

- **No schema change, no new table** — confirmed in the spec ("always
  regenerate, no caching"). Nothing here touches `database_manager.py`'s
  `init_db()`.
- **Both report endpoints are synchronous** — a single request blocks on
  rendering (including the one executive-summary LLM call for the
  per-project report) and returns the finished PDF. No background job/poll,
  matching the spec's "downloadable" framing and the existing
  `reporting_model_name` being a small/local model call, not a long agent
  run.
- **`backend/Dockerfile`'s `prod` stage already `COPY . /app`s the whole
  `backend/` tree, and `dev` bind-mounts it** — new non-`.py` files under
  `src/templates/reports/` ship with zero packaging changes either way;
  this is only confirmed, not something B1 needs to add.
- **Filenames are built in the router, not the service** — `ReportService`
  returns raw PDF `bytes`; the router (which already knows the target's/
  project's name from the same lookup) builds
  `{slugified-name}-report-{YYYY-MM-DD}.pdf` for the `Content-Disposition`
  header. The dashboard button passes its own filename to `downloadFile`
  independently (it already has the name/date), so the two are expected to
  match but neither reads the other.

## Subtasks

### Part B0 — Docker: WeasyPrint's native dependencies (do first, blocks everything)

**B0 — Add WeasyPrint's runtime libraries to `backend/Dockerfile`**
- **Changes**: In the `base` stage of `backend/Dockerfile` (before the `dev`/
  `prod` split, so both get it), add an `apt-get install -y --no-install-
  recommends` of WeasyPrint's documented runtime dependencies for Debian:
  `libpango-1.0-0`, `libpangocairo-1.0-0`, `libpangoft2-1.0-0`,
  `libgdk-pixbuf2.0-0`, `libcairo2`, `shared-mime-info`, `fonts-dejavu-core`
  (a fallback font so unstyled text never silently fails to render), then
  `rm -rf /var/lib/apt/lists/*`. Confirm the exact package list against
  WeasyPrint's own install docs for the pinned version at implementation
  time — Debian package names occasionally shift between `slim` releases.
- **Test**: N/A — infra change. **Verification** (via the `run` skill):
  `docker compose build momos-backend` succeeds, and
  `docker compose run --rm momos-backend python -c "import weasyprint"`
  exits 0 with no `OSError`/`cannot load library` traceback.
- **Difficulty / model**: Easy — Haiku. A documented, fixed apt package
  list with a copy-paste template (every other `apt-get install` line in
  this repo's Dockerfiles is the same shape) — the only judgment call is
  confirming the package names, which is a lookup, not a design decision.

### Part B — Backend: rendering + data assembly

**B1 — Report templates + pure rendering module** (depends on B0 only for
the later verification step; can be written in parallel with B0)
- **Changes**: Add `weasyprint` and `jinja2` to `backend/pyproject.toml`'s
  dependencies (confirm `jinja2` isn't already pulled in transitively
  before adding it explicitly — it is not a direct dependency of anything
  in the current list). New `backend/src/templates/reports/`:
  - `report.css` — plain typography; severity colors copied from the
    dashboard's own `main.css` values so a PDF's severity coloring matches
    the dashboard's (`--status-critical: #db1212`, `--status-high:
    #ef4444`, `--status-medium: #f87171`, `--status-low: #fca5a5`,
    informational: `main.css`'s `--text-gray` value — read the current
    value at implementation time rather than guessing it here).
  - `_target_section.html` — a Jinja2 partial: target metadata header
    (name, ipv4, ipv6, ports, description) + a vulnerability list sorted
    by severity (already sorted by the caller — see B4), each entry
    showing name, a `severity-{level}`-classed badge, CVSS v4 vector +
    score, proof-of-concept, `found_by_model`, `created_at`; renders "No
    vulnerabilities were found for this target." when the list is empty.
  - `target_report.html` — wraps one `_target_section.html` include plus a
    page header (project name, generation date).
  - `project_report.html` — authorization cover section, executive-summary
    section (severity-counts table + narrative text), then one
    `_target_section.html` include per target.
  New `backend/src/core/report_rendering.py`:
  - A module-level Jinja2 `Environment(loader=FileSystemLoader(...))`
    pointed at `src/templates/reports/`.
  - `render_target_report(context: dict) -> str` — context shape:
    `{"project_name": str, "generated_at": datetime, "target": {"name":
    str, "ipv4": str|None, "ipv6": str|None, "ports": list[int],
    "description": str|None}, "vulnerabilities": [{"name": str, "severity":
    str, "cvss4_vector": str, "cvss4_score": float, "proof_of_concept":
    str, "found_by_model": str|None, "created_at": datetime}, ...]}`
    (already severity-sorted, possibly empty).
  - `render_project_report(context: dict) -> str` — context shape:
    `{"project_name": str, "generated_at": datetime, "authorization":
    {"acknowledged_by": str, "description": str, "host_range": str,
    "port_range_start": int, "port_range_end": int, "acknowledged_at":
    datetime} | None, "severity_counts": {"critical": int, "high": int,
    "medium": int, "low": int, "informational": int}, "executive_summary":
    str, "target_sections": [<same shape as the per-target context's
    "target"/"vulnerabilities" keys, one dict per target>, ...]}`.
  - `html_to_pdf(html: str) -> bytes` — `weasyprint.HTML(string=html,
    base_url=...).write_pdf()`, `base_url` set so `report.css` resolves as
    a relative stylesheet link (or inline the CSS directly into the
    template via a `<style>` tag — implementer's choice, whichever
    WeasyPrint handles more reliably in practice).
- **Test**: `tests/unit/core/test_report_rendering.py` — feed a small
  hand-built context dict into `render_target_report`/`render_project_report`
  and assert the resulting HTML string contains the expected target/
  project name, each vulnerability's name and severity label, and (for an
  empty vulnerability list) the "No vulnerabilities were found" sentence;
  assert the project-report context's authorization fields and severity
  counts appear in the output. Separately, `html_to_pdf("<html><body>
  test</body></html>")` returns `bytes` starting with `b"%PDF"` — proves
  WeasyPrint actually runs end-to-end on real input, not a mocked return
  value.
- **Difficulty / model**: Hard — Sonnet. New infrastructure end to end
  (Jinja2 wiring, CSS, WeasyPrint's HTML/CSS subset quirks) in a file that
  becomes a client-facing deliverable — worth a careful pass, not a
  template copy.

**B2 — `VulnerabilityService.get_all_in_target`** (independent, can run in
parallel with B0/B1)
- **Changes**: Add `VulnerabilityService.get_all_in_target(target_id: str)
  -> List[Vulnerability]` to `backend/src/services/vulnerability_service.py`,
  wrapping the already-existing `db_manager.get_all_vulnerabilities_in_target`
  — the one-line pattern `get_all_in_project` already uses for its own
  `db_manager` call. (`get_all_vulnerabilities_in_target` itself already
  exists in `database_manager.py`; only the service-layer wrapper is
  missing, since nothing has needed a per-target vulnerability list until
  now.)
- **Test**: Add one case to `tests/unit/services/test_vulnerability_service.py`
  alongside the existing `get_all_in_project` test, same shape.
- **Difficulty / model**: Easy — Haiku. A one-line wrapper matching an
  existing method in the same file line for line.

**B3 — Executive-summary LLM helper** (independent, can run in parallel
with B0/B1/B2)
- **Changes**: Add `ExecutiveSummaryGenerationException(Exception)` to
  `backend/src/utils/exceptions.py`, same one-liner style as the file's
  existing exceptions. New `backend/src/core/executive_summary.py`:
  `async def generate_executive_summary(model_name: str, project_name: str,
  severity_counts: dict[str, int], vulnerabilities_by_target: dict[str,
  list[Vulnerability]]) -> str`. Raises `ModelNotSelectedException` (reused
  from `src/utils/exceptions.py`, not a new one — see Scope note point 4)
  immediately if `model_name` is empty, without constructing a `ChatOllama`
  client. Otherwise builds a prompt summarizing the severity counts and
  target/finding names (not full proof-of-concept text — keep the prompt
  short; the model is writing a narrative, not re-verifying evidence),
  calls `ChatOllama(model=model_name, base_url=ollama_manager.base_url,
  **({"client_kwargs": {"headers": ollama_manager.headers}} if
  ollama_manager.headers else {})).ainvoke(prompt)` (same
  `ollama_manager`-sourced connection the rest of the agent pipeline uses —
  see `reporting_agent.py::changeModel` for the exact header-conditional
  pattern this copies), and returns `response.content`. Any exception from
  the `ainvoke` call is caught and re-raised as
  `ExecutiveSummaryGenerationException` with the original error's message.
- **Test**: `tests/unit/core/test_executive_summary.py` — mock
  `ChatOllama.ainvoke` (a boundary mock of a real external system, not of
  the function under test) to return a canned `AIMessage`, assert its
  `.content` is returned and the prompt passed to it mentions the given
  project name and severity counts; assert calling with `model_name=""`
  raises `ModelNotSelectedException` without `ChatOllama` ever being
  constructed (patch `ChatOllama.__init__` to raise if called, proving the
  guard short-circuits); assert an `ainvoke` exception is wrapped into
  `ExecutiveSummaryGenerationException`, not propagated raw.
- **Difficulty / model**: Hard — Sonnet. Prompt design plus the
  empty-model short-circuit and exception-wrapping are real judgment calls,
  not a template fill-in.

**B4 — `ReportService`** (depends on B1 + B2 + B3)
- **Changes**: New `backend/src/services/report_service.py`:
  - `ReportService.generate_target_report(target_id: str) -> bytes` —
    `db_manager.get_target(target_id)`, raising
    `TargetDoesNotExistException` if `None`; `db_manager.get_project(target.
    project_id)` for the project name; `VulnerabilityService.
    get_all_in_target(target_id)`, sorted `reverse=True` by `cvss4_score`;
    assembles the B1 context dict; `report_rendering.render_target_report(...)`
    then `report_rendering.html_to_pdf(...)`.
  - `ReportService.generate_project_report(project_id: str) -> bytes` —
    `db_manager.get_project(project_id)`, raising
    `ProjectDoesNotExistException` if `None`; `db_manager.
    get_latest_acknowledgment(project_id)` for the authorization section
    (`None` renders as no authorization section — see spec's own edge case:
    shouldn't be reachable given Milestone 1's run-start gate, but this
    service must not crash if it somehow is); `db_manager.
    get_all_targets_in_project(project_id)`; for each target,
    `VulnerabilityService.get_all_in_target`, severity-sorted the same way
    as above, assembled into one `target_sections` entry per target;
    aggregate `severity_counts` across every target's vulnerabilities (via
    `severity_label(v.cvss4_score)`, reused — not re-derived); if the total
    count is `0`, skip `executive_summary.generate_executive_summary`
    entirely and use the fixed sentence "No vulnerabilities were found
    during this engagement." (per spec decision — no point calling an LLM
    to summarize nothing); otherwise call it with `ProjectService.
    get_project_settings(project_id).reporting_model_name`. Any exception
    out of `generate_executive_summary` (`ModelNotSelectedException` or
    `ExecutiveSummaryGenerationException`) propagates unchanged — the whole
    report generation fails, per the spec's decision.
- **Test**: `tests/unit/services/test_report_service.py` — monkeypatch
  `db_manager`, `VulnerabilityService`, `report_rendering`, and
  `executive_summary` (all legitimate collaborator mocks — `ReportService`'s
  own job is exactly "call these in the right order with the right data",
  which is what gets asserted). Cases: a target with vulnerabilities out of
  severity order gets them passed to `render_target_report` already sorted
  descending; a project with zero vulnerabilities across all targets never
  calls `generate_executive_summary` and uses the fixed sentence instead
  (assert the mock's call count is 0); a project with findings calls
  `generate_executive_summary` with the project's `reporting_model_name`
  and the aggregated severity counts; a `ModelNotSelectedException` raised
  by the mocked `generate_executive_summary` propagates out of
  `generate_project_report` unchanged (not swallowed into a partial
  report); a missing target/project raises the matching `*DoesNotExist*`
  exception before touching anything else.
- **Difficulty / model**: Hard — Sonnet. The real orchestration logic of
  this milestone — the no-findings LLM-skip branch and exception
  propagation both need to be exactly right, not just plausible.

**B5 — Report router** (depends on B4)
- **Changes**: New `backend/src/routers/report_router.py`:
  - `GET /target/{target_id}/report` → `ReportService.
    generate_target_report(target_id)` → on success, `fastapi.Response(
    content=pdf_bytes, media_type="application/pdf", headers={
    "Content-Disposition": f'attachment; filename="{filename}"'})` where
    `filename` is `f"{slug(target.name)}-report-{date.today().isoformat()}.pdf"`
    (a small local `slug()` helper: lowercase, replace runs of
    non-alphanumeric characters with `-`, strip leading/trailing `-` — this
    needs the target's name, so the router re-fetches it via
    `TargetService.get_target` rather than having `ReportService` return a
    `(bytes, name)` tuple, keeping `ReportService`'s return type a plain
    `bytes` for B4's own tests). Catches `TargetDoesNotExistException` →
    404, `ModelNotSelectedException` → 400, `ExecutiveSummaryGenerationException`
    → 502, any other exception → 500 (same try/except-chain convention
    every other router in this repo already uses, e.g. `target_router.py`).
  - `GET /project/{project_id}/report` → `ReportService.
    generate_project_report(project_id)`, same `Response`/filename/status
    pattern, `ProjectDoesNotExistException` → 404 added to the chain.
  - Register `report_router` in `backend/main.py`'s `app.include_router(
    report_router, prefix="/api")` list, alongside the other routers.
- **Test**: `tests/unit/routers/test_report_router.py` (FastAPI
  `TestClient`, `ReportService` mocked at the boundary — this is a router
  test, not a re-test of B4's own logic) — `generate_target_report`
  returning bytes yields a `200` with `Content-Type: application/pdf` and a
  `Content-Disposition` header containing `.pdf`; each of the four
  exception types above yields its documented status code; same four cases
  mirrored for the project endpoint.
- **Difficulty / model**: Hard — Sonnet. Close to the existing routers'
  template, but the four-way exception-to-status mapping has to exactly
  match B4's real exception types, and a wrong mapping here would silently
  mislead the dashboard's own error handling (F3/F4) about what actually
  failed — worth a careful pass rather than a mechanical copy (rule 6: when
  unclear, round up a tier).

### Part F — Dashboard

**F1 — Regenerate the OpenAPI client** (depends on B5 running locally)
- **Changes**: Run `yarn api:sync` against a running backend with B5
  merged, committing the regenerated `dashboard/src/api/*.gen.ts` files.
  Not used directly by F3/F4 (see Scope note point 5) — this only keeps the
  checked-in client in sync with the real schema, the same convention every
  other backend endpoint addition in this repo follows.
- **Test**: N/A — generated code; `yarn type-check` passing afterward is
  the check.
- **Difficulty / model**: Easy — Haiku. Mechanical, a one-command step
  this repo already has a fixed convention for.

**F2 — Shared download utility** (independent of the backend; can be
written in parallel with Part B)
- **Changes**: New `dashboard/src/utils/download.ts`: `export async
  function downloadFile(url: string, filename: string): Promise<void>` —
  `fetch(url)`; if `!response.ok`, `throw new Error(...)` (including the
  response status, so a caller's `catch` can show something useful rather
  than silently downloading an HTML/JSON error body as if it were a PDF);
  otherwise `response.blob()`, `URL.createObjectURL(blob)`, create a
  detached `<a>` with that `href` and the given `download` filename, click
  it, then `URL.revokeObjectURL(...)` and remove the element.
- **Test**: `dashboard/tests/unit/utils/download.spec.ts` (vitest) — mock
  `global.fetch` to resolve with a successful `Response`-like object
  wrapping a `Blob`; assert `URL.createObjectURL` is called with that blob
  and an anchor's `click()` fires with the expected `download` attribute;
  mock a non-ok response and assert the function rejects instead of
  proceeding to create any object URL (verify by breaking the ok-check and
  confirming this test goes red, per rule 2.1).
- **Difficulty / model**: Easy — Haiku. A small, well-specified utility
  following a well-known browser pattern, with a clear template even
  though no in-repo precedent exists for it.

**F3 — "Generate Report" button in `Targets.vue`** (depends on F2; can
start once F2's interface is agreed even before F2 merges, but needs it to
run)
- **Changes**: Add a new icon button to each target row in
  `dashboard/src/components/OverviewPage/Targets.vue`, in the same action
  cluster as the existing run/settings/delete buttons, disabled under the
  same `isTargetBusy(t)` condition those already use (`:class="{ disabled:
  isTargetBusy(t) }"` / guarded `@click`). On click:
  `downloadFile(`/api/target/${t.id}/report`, `${t.name}-report-${
  todayIsoDate()}.pdf`)` inside a `try`/`catch` that `toast.error(...)` on
  failure, matching this file's existing `toast` usage. Icon choice (a
  document/download glyph) is this subtask's own call, confirmed in visual
  review (F5) rather than specified here.
- **Test**: Component test alongside this file's existing test (check
  `dashboard/tests/unit/components/OverviewPage/` for the current
  `Targets` test file and extend it, rather than creating a second one) —
  the button is `disabled`/unclickable when `isTargetBusy(t)` is true;
  clicking it when not busy calls the (mocked) `downloadFile` with the
  target's report URL and a filename containing the target's name; a
  rejected `downloadFile` surfaces a `toast.error` call.
- **Difficulty / model**: Hard — Sonnet. A real Vue component change
  wired into existing busy-state and error-toast conventions inside an
  already dense row — a judgment call on exactly where/how it fits, not a
  copy of an existing button.

**F4 — "Generate Report" button in `Vulnerabilities.vue`** (depends on F2;
independent of F3, different file, same shape of change)
- **Changes**: Add a "Generate Report" button near this component's filter
  bar/header in `dashboard/src/components/Vulnerabilities/Vulnerabilities.vue`,
  disabled while any target in the current project is busy (this component
  already reads `projectTargets`; reuse whatever busy-state signal F3
  establishes for `isTargetBusy` rather than re-deriving a second
  definition of "busy" — if that check lives only inside `Targets.vue`
  today, lift it to a shared composable/store helper as part of this
  subtask so both components read the one definition, per rule 4). Same
  `downloadFile`/try-catch/toast pattern as F3, calling
  `/api/project/${store.openedProject}/report`.
- **Test**: Equivalent assertions to F3's test, in this component's own
  test file.
- **Difficulty / model**: Hard — Sonnet. Same reasoning as F3, plus the
  busy-state sharing decision.

**F5 — Visual review (rule 5)** — not a coding subtask, no model
assignment; done by whoever implements F3/F4 as the last step before
either is considered finished.
- Screenshot states: the `Targets.vue` row button (default, disabled/busy,
  hover), the `Vulnerabilities.vue` button (default, disabled), the error
  toast triggered by a failed/mocked request, and a check that a long
  target/project name doesn't break either row's layout. Publish as one
  Artifact (per-component screenshots labelled by state), get explicit user
  sign-off before F3/F4 are marked done — type-checking and the component
  tests above are not a substitute for this.

### Part T — Integration test

**T1 — End-to-end PDF generation** (depends on B4; independent of Part F
entirely)
- **Changes**: New `tests/integration/test_report_generation.py`
  (testcontainers Postgres, the existing integration-test convention — no
  `live_tools` marker, since nothing here needs Docker-based Kali/Ollama;
  the executive-summary LLM call is mocked at the `ChatOllama` boundary,
  same as B3's unit test, just now exercised through a real database).
  Seeds a real `Project` (with a `ProjectScope` and an
  `AuthorizationAcknowledgment`), a real `Target`, and a couple of real
  `Vulnerability` rows via the actual `db_manager`, then calls
  `ReportService.generate_target_report` and
  `ReportService.generate_project_report` for real (real Jinja2 render,
  real WeasyPrint call) and asserts both return `bytes` starting with
  `b"%PDF"`.
- **Test**: This *is* the test — it exists specifically to prove the chain
  B1's and B4's unit tests only ever exercise piecewise (mocked
  collaborators on each side) actually works wired together against a
  real database.
- **Difficulty / model**: Hard — Sonnet. Integration-test fixture wiring
  (seeding a real `Project`/`Target`/`Vulnerability` graph) plus it's the
  one place a real template/CSS/WeasyPrint mistake from B1 would actually
  surface.

## Sequencing

1. **B0** first and alone — nothing in Part B can be verified end-to-end
   without it, though B1–B3 can be *written* in parallel with it since none
   of their own unit tests need a real container.
2. **B1**, **B2**, **B3** in parallel — independent files, no shared
   dependency between them.
3. **B4** after B1 + B2 + B3 all land.
4. **B5** after B4.
5. **F1** after B5 is running locally (needs the live OpenAPI schema to
   regenerate against). **F2** is independent of the entire backend and can
   be written any time, in parallel with Part B.
6. **F3** and **F4** both depend on F2; launch together once F2 lands —
   different files, same shape of change. Decide the shared busy-state
   helper (Scope note under F4) when F3 is implemented, so F4 can reuse it
   rather than defining it twice.
7. **F5** last, once F3 + F4 both land.
8. **T1** after B4 — independent of Part F entirely, can run in parallel
   with it.

Launch B1/B2/B3 together once B0 is underway. Launch F3/F4 together once
F2 lands. Launch T1 alongside whichever Part F batch is in flight, since it
only depends on the backend.

## Open questions

- **Exact WeasyPrint-required apt package list for the pinned Debian base
  (B0)** — the list in B0 is WeasyPrint's documented set as of this
  writing; confirm against the actual pinned `python:3.12-slim` tag and
  WeasyPrint version when B0 is implemented, not guessed here.
- **Exact icon for the two "Generate Report" buttons (F3/F4)** — left to
  whoever implements them, confirmed in F5's visual review rather than
  specified in this plan.
- **Whether `Targets.vue`'s busy-state check needs lifting into a shared
  helper for `Vulnerabilities.vue` to reuse (F4)** — depends on how F3
  ends up structuring it; a judgment call at implementation time, not a
  product decision.
