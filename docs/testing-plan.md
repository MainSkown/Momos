# Unit/Integration Testing Plan — Backend & Dashboard

Status: **implemented and running** — the suite described here is in place, runs
in CI, and has been used to ship Milestones 1-4 of the release plan. Run it locally
with `pytest` from `backend/` and `yarn test` + `yarn type-check` from `dashboard/`.

## Goals

- Both repos currently have **zero** test infrastructure (confirmed: no
  `pytest`/`vitest`/`jest` dependency, no `tests/` dir, no `*.spec.*` file
  anywhere).
- Tests must find real bugs in existing code, not just assert mocks return
  what they were told to return (CLAUDE.md §2.1 — no tautological tests).
- No test may require *this project's* Kali container (`kalilinux/kali-
  rolling:latest`, as hardcoded in `kali_manager.py`) or an Ollama container.
  Real Postgres+pgvector is allowed (it's neither), and so is a real,
  generic/minimal Docker container built or pulled solely for tests — see
  §1.4a.
- Finding real bugs and making regressions easy to catch outweighs test
  speed. Where those trade off against each other (the live-tool-execution
  tier especially), prefer the slower, more faithful test — see §1.4a.
- Tests before running code, per CLAUDE.md §2 — this plan's own
  implementation subtasks each write their test(s) before the code they
  validate is exercised.

## Decisions locked in with the user

| Question | Decision |
|---|---|
| Backend integration DB | `testcontainers-python`, ephemeral `pgvector/pgvector:pg16` container per test run |
| Backend integration scope | Every router/feature gets its own real-HTTP + real-Postgres integration test (new §1.4b), on top of (not instead of) the `DatabaseManager` suite and the mocked router/service unit tests — Docker/Kali/Ollama/LLM are mocked only at the external boundary, everything in-process (router → service → `db_manager`) runs unmodified |
| Frontend scope | Vitest unit + component tests only (no Playwright/e2e this round) — reconfirmed: mounted-component tests (mocked `@/api`/websocket) are this round's "integration" level for the dashboard, real e2e stays out of scope |
| CI | Add a GitHub Actions workflow now, running both suites |
| Execution | Plan only for this task; implementation is a separate follow-up |
| Kali *session* tests (exec/lifecycle plumbing) | Real Docker container, but a lightweight generic image (e.g. `alpine`) — not the project's Kali image |
| Tool-correctness tests (nmap/hydra/gobuster/searchsploit/metasploit/FTP/SSH/telnet) | Real, live execution against disposable target containers — not just output-parsing against recorded strings |
| Speed vs. bug-finding | Bug-finding and easy regression-checking win; the live-tool tier is allowed to be slow, kept as its own CI job/marker so it doesn't slow down the fast suite |

---

## Crawler reports (full detail per area)

21 Haiku crawlers each read one area of the codebase in full and wrote a
bug-hunting-focused test spec for it (what to test, why, which tier, plus a
"testability blockers" section). Those specs are far more detailed than
this document could stay readable at — each is preserved verbatim under
`docs/testing-crawler-reports/`. The sections below (§1.4, §2.3) pull
forward only the highest-priority findings from each; **whoever implements
a given area's tests should read that area's full report first**, not just
the summary here.

| Area | File | Headline finding |
|---|---|---|
| `agent_tools.py` | [agent-tools.md](testing-crawler-reports/agent-tools.md) | 18 numbered bugs/gaps, incl. all `^...$` validators bypassed by a trailing `\n` (shell-injection relevant) |
| `agent.py`, `run_registry.py`, `agent_checkpointer.py` | [agent-core-files.md](testing-crawler-reports/agent-core-files.md) | Possible approval bypass on resume; global slot semaphore can be over-released |
| `roles/agents/*.py`, `roles/common.py` | [role-agents-graphs.md](testing-crawler-reports/role-agents-graphs.md) | `finish_summary`/`scouting_done` lost on resume because the loop exits before the agent node checkpoints it |
| `roles/tools/*.py` | [role-tools-modules.md](testing-crawler-reports/role-tools-modules.md) | Single-agent `report_outcome` skips the evidence-verification check that pentesting applies to the same transition |
| `kali_manager.py` | [kali-manager.md](testing-crawler-reports/kali-manager.md) | nftables egress fails *open* (default-accept) if any rule after the OUTPUT chain fails to apply |
| `kali_session.py`, `kali_user.py`, `kali_registry.py` | [kali-session-user-registry.md](testing-crawler-reports/kali-session-user-registry.md) | `create_user` has no dedupe — double-creation doubles every websocket hook |
| `database_manager.py` | [database-manager.md](testing-crawler-reports/database-manager.md) | Confirms §1.0's eager-connect issue in full detail; `clear_model_references` misses 4 of 6 model-name fields |
| `config.py`, `ollama_manager.py`, `pipeline_modes.py`, `tool_groups.py` | [core-config-ollama-misc.md](testing-crawler-reports/core-config-ollama-misc.md) | `database_url` doesn't percent-encode credentials — a password containing `@` silently corrupts the connection string |
| `agent_service.py` | [agent-service.md](testing-crawler-reports/agent-service.md) | The per-project "run claim" isn't released if anything between claiming it and the first `try` raises — permanent project lockout until restart |
| Remaining services | [remaining-services.md](testing-crawler-reports/remaining-services.md) | `ollama_service.download_model` has a real check-then-act race that can queue the same model twice |
| `routers/*.py` | [routers.md](testing-crawler-reports/routers.md) | Exact per-endpoint list of which typed exceptions map to the right status vs. fall through to a generic 500 |
| `websocket/*.py`, `utils/*.py` | [websocket-utils.md](testing-crawler-reports/websocket-utils.md) | Async hook dispatch means a throwing hook never reaches the registry's own `except` — silent failure |
| `schemas/*.py` | [schemas.md](testing-crawler-reports/schemas.md) | SQLModel `table=True` classes likely skip Pydantic validation on direct construction — CVSS vector validation may be bypassable |
| `OverviewPage/*` (incl. `AgentRunButton.vue`, `UserConsole.vue`) | [frontend-overview-page.md](testing-crawler-reports/frontend-overview-page.md) | WS hooks registered in `onMounted` are never removed in `onUnmounted` — each remount leaks a handler |
| `HistoryPage/*` | [frontend-history-page.md](testing-crawler-reports/frontend-history-page.md) | `SessionDetail`'s `loadVectors` swallows API errors into an empty list instead of the error view |
| `ProjectSettingsPage/*` | [frontend-project-settings-page.md](testing-crawler-reports/frontend-project-settings-page.md) | Out-of-order project loads can autosave project A's data under project B's id after a fast switch |
| `Settings/*` | [frontend-settings-components.md](testing-crawler-reports/frontend-settings-components.md) | A failed model delete (non-200) shows no error and no feedback at all |
| `Vulnerabilities/*` | [frontend-vulnerabilities-components.md](testing-crawler-reports/frontend-vulnerabilities-components.md) | Already merged into §2.3 below in full |
| `MainPage/*`, `App.vue`, `AppHeader.vue` | [frontend-mainpage-app-shell.md](testing-crawler-reports/frontend-mainpage-app-shell.md) | `ToolsBar`'s Kali-status watcher has no project-id check, so a stale response can show the wrong project's container status |
| `reusable/*` | [frontend-reusable-components.md](testing-crawler-reports/frontend-reusable-components.md) | `HoverMenu`/`Tooltip` share a `parsePixels` bug that misparses non-`px` CSS units |
| `store/`, `websockets/`, `tools.ts`, `types.ts` | [frontend-store-websocket-tools-ts.md](testing-crawler-reports/frontend-store-websocket-tools-ts.md) | `websocket_client.ts` has no reconnect logic at all; a dropped connection never recovers |

---

## 1. Backend (`backend/`)

### 1.0 Necessary source change: `DatabaseManager`'s eager connection

**This blocks everything else in this section and must land first.**
`database_manager.py` ends with `db_manager =
DatabaseManager(settings.database_url)` at module level, and
`DatabaseManager.__init__` calls `self.init_db()` unconditionally —
which opens a real blocking connection to Postgres and runs `CREATE
EXTENSION IF NOT EXISTS vector`, `create_all`, and several `ALTER TABLE`
statements. Because `src/core/__init__.py` imports `db_manager` at
package-init time, **importing almost any backend module** (every
service, every router — anything that does `from src.core... import
...`) triggers a real network call to Postgres before any test code or
mock fixture ever runs. No unit test file can even be *collected*, let
alone pass, without a live, correctly-provisioned Postgres already
running — which quietly reintroduces exactly the dependency the entire
mocking strategy in §1.3 exists to avoid.

Fix: split construction from connection.
- `DatabaseManager.__init__` keeps `self.engine = create_engine(db_url, ...)`
  (cheap and lazy — SQLAlchemy doesn't open a socket until first use) but
  stops calling `self.init_db()` itself.
- `main.py`'s `lifespan` startup calls `db_manager.init_db()` explicitly, as
  its first line — *before* the existing `db_manager.
  mark_orphaned_sessions_aborted()` call, which queries tables `init_db()`
  creates and would otherwise break silently if the two calls were ever
  reordered. Same production behavior as today (the DDL still runs exactly
  once, at process startup) — just explicit instead of hidden inside
  `__init__`/import time.
- `pg_container` (§1.3) explicitly constructs a `DatabaseManager` against
  the testcontainer and calls `.init_db()` itself, mirroring main.py's
  explicit call. Every other fixture/test that patches `db_manager` never
  touches `init_db()` at all.

Small edit, but ordering-sensitive (the `main.py` call order) — this is a
Sonnet task, not Haiku, and the first thing built in Phase 0 since every
other backend subtask is blocked on it.

### 1.1 Tooling (dev dependencies, added to `pyproject.toml`)

- `pytest`, `pytest-asyncio` — test runner + async support (websocket router,
  agent graph code is async).
- `pytest-mock` — thin `mocker` fixture over `unittest.mock`.
- `pytest-cov` — coverage reporting.
- `httpx` — FastAPI's `TestClient` needs it explicitly (not a direct dep today).
- `testcontainers[postgres]` — ephemeral Postgres+pgvector for `DatabaseManager`
  integration tests.
- `langchain-core`'s `FakeListChatModel` (already a transitive dep via
  `langchain-ollama`/`langgraph`) — stand-in LLM for agent/graph tests, so no
  real Ollama call ever happens, in *any* tier including §1.4a.
- `pytest-timeout` — bounds the live-tool-execution tests (§1.4a) so a hung
  real exec/network call fails the test instead of hanging CI.
- No new package needed for the live-container tiers below — the backend
  already depends on `docker` (used by `kali_manager.py` itself), which is
  reused directly to build/run the test-only images and target containers
  with full control over the shared network.

### 1.2 Layout

```
backend/tests/
  conftest.py                   # shared fixtures (see 1.3)
  docker/
    pentest-tools.Dockerfile    # minimal image: nmap, hydra, gobuster,
                                 # exploitdb, openssh-client, ftp, telnet,
                                 # metasploit-framework — NOT the project's
                                 # kalilinux/kali-rolling image
    ssh-target.Dockerfile       # minimal sshd + seeded weak test account
    ftp-target.Dockerfile       # minimal vsftpd + seeded account/files
    telnet-target.Dockerfile    # minimal telnetd
    http-target/                # nginx:alpine + seeded file tree for gobuster
  unit/
    services/                   # one file per service module
    routers/                    # one file per router, TestClient + mocked service
    kali/                       # kali_manager/kali_session/kali_user/kali_registry, mocked docker
    ollama/                     # ollama_manager/ollama_service, mocked ollama client
    agent/                      # agent.py, agent_tools.py, roles/*, mocked LLM
  integration/
    test_database_manager.py    # real Postgres+pgvector via testcontainers
    test_kali_session.py        # real generic container, §1.4a tier 1
    api/                        # §1.4b — real TestClient+DB, boundary-mocked
      conftest.py                # api_integration_client fixture
      test_project_api.py
      test_target_api.py
      test_kali_api.py
      test_ollama_api.py
      test_agent_api.py
      test_vulnerability_api.py
      test_session_api.py
      test_websocket_api.py
    tools/                      # real pentest-tools image + target containers,
      test_nmap.py              # §1.4a tier 2 — one file per tool
      test_hydra.py
      test_gobuster.py
      test_searchsploit.py
      test_metasploit.py
      test_ftp_probe.py
      test_ssh_probe.py
      test_telnet_probe.py
      test_terminal_session.py
```

### 1.3 Key fixtures (`conftest.py`)

- `fake_db_manager` — a `MagicMock(spec=DatabaseManager)` monkeypatched over
  `src.core.database_manager.db_manager` (the module-level singleton every
  service imports), so service tests exercise real service logic against a
  controllable fake.
- `api_client` — FastAPI `TestClient(app)` with services mocked at the
  router-test layer (routers call `TargetService.xxx` etc. directly, so patch
  those).
- `fake_docker_client` — stub for `docker.from_env()` used by
  `kali_manager.py`, returning fake container objects with scripted
  `exec_run`/`status`/`stop` behavior — never touches real Docker/Kali.
- `fake_ollama_client` — stub for the `ollama` package's client, scripted
  `list()`/`pull()`/`chat()` responses — never touches real Ollama.
- `fake_llm` — `FakeListChatModel` (or a small custom `Runnable`) swapped in
  for whatever `ChatOllama`/`langchain-ollama` instance the agent code
  constructs, returning scripted tool-call sequences.
- `pg_container` (session-scoped, `integration/` only) —
  `testcontainers.postgres.PostgresContainer("pgvector/pgvector:pg16")`,
  yields a `DatabaseManager` pointed at it.
- `generic_container` (session-scoped, `test_kali_session.py` only) — a real,
  plain `alpine` container started via the `docker` SDK, used to exercise
  `KaliManager`/`KaliSession`'s actual exec/timeout/cleanup plumbing for real
  without needing any pentesting binaries.
- `docker_network` (session-scoped, `tools/` only) — a dedicated bridge
  network so the pentest-tools container and each target container can
  resolve each other by name.
- `pentest_tools_image` (session-scoped, built once, `tools/` only) — builds
  `backend/tests/docker/pentest-tools.Dockerfile` via `client.images.build`.
- `http_target` / `ssh_target` / `ftp_target` / `telnet_target`
  (session-scoped, `tools/` only) — the four target containers under
  `backend/tests/docker/`, each seeded with known, fixed state (a file tree,
  a weak test account, etc.) so assertions can check for *specific* expected
  results, not just "something came back."
- `live_kali_session` (`tools/` only) — a real `KaliManager`/`KaliSession`
  pointed at `pentest_tools_image` on `docker_network` instead of the
  production image (see the `image` override described in §1.4a), so
  `create_pentest_tools`/`create_guided_session_tools`/`create_terminal_tools`
  run completely unmodified end-to-end against it.

### 1.4 What to test, by module — and why (bug-hunting targets)

**Services** (`src/services/*.py`) — unit, `fake_db_manager`:
- `target_service.py`: `update_target`'s port-range check (`1 <= port <=
  65535`, boundary values 0/1/65535/65536), IPv4/IPv6 validation. Note the
  validation uses a bare `except:` around `IPv4Address`/`IPv6Address` — write
  a test that locks down the *intended* behavior (reject malformed input)
  rather than the bare-except itself, so a future narrowing of that except
  clause is caught if it silently changes behavior.
- `vulnerability_service.py`: `update_vulnerability` preserves
  `found_in`/`related_to_project`/`found_by_model`/`created_at` from the
  existing row rather than the incoming body — test that a payload trying to
  overwrite those fields is actually ignored.
- `test_session_service.py`: `get_session_detail`'s derived `vector_counts`/
  `vulnerability_count` math (dedup by `linked_vulnerability_id`, vectors with
  no linked vulnerability not counted, every `AttackVectorStatus` present even
  at zero); `delete_session` refusing a `RUNNING` session.
- `project_service.py`, `kali_service.py`, `ollama_service.py`: CRUD
  passthroughs plus any branching (e.g. `kali_service.get_client`'s
  active-vs-pending lookup order). Crawled in full; concrete targets:
  `target_service.update_target` with `ports=None` raises `TypeError` not
  `ValueError` (the `all(...)` generator chokes) — likely bug, decide intent;
  `vulnerability_service.update_vulnerability`'s field-preservation test
  should assert the *exact* fields kept, since `VulnerabilityBase` not
  declaring them is what prevents a `TypeError: multiple values`  — a field
  added there later must fail loudly, not silently break provenance;
  `ollama_service.download_model` has a real check-then-act race (two
  concurrent calls for the same model can both pass the "already queued"
  check before either appends — `asyncio.gather` the two calls); its
  `_download_worker` must not stop the queue when one pull raises (`finally`
  must still call `task_done` and clear `_current_download`);
  `delete_model` must not call `db_manager.clear_model_references` if the
  Ollama delete itself failed (ordering test). Testability blocker: the
  module-level singletons (`db_manager`, `ollama_manager`, `kali_registry`,
  `kali_user_registry`, `ws_registry`) are imported by name into each
  service module, so **patches must target the consuming module's name**
  (e.g. `src.services.target_service.db_manager`), never the source module —
  this applies project-wide, not just here (see §1.3).

**Routers** (`src/routers/*.py`) — unit, `api_client` + service mocked:
- Status-code mapping per endpoint, especially where a service raises a
  typed exception (`SessionDoesNotExistException` → 404,
  `SessionIsRunningException` → 409/400, `AgentAlreadyRunningException`,
  `ModelNotSelectedException`, etc.) — verify **every** endpoint that can hit
  one of these actually catches it specifically rather than falling through
  to the generic `except Exception` → 500 branch every router also has. This
  is exactly the kind of thing that regresses silently when an endpoint is
  copy-pasted without its sibling's specific `except` clause.
- Request/response shape for the happy path (one test per endpoint minimum).
- Full detail incl. the exact per-endpoint exception→status table:
  [routers.md](testing-crawler-reports/routers.md). Confirmed gaps: target
  PUT/POST, project GET/PUT settings, and ollama POST all return a generic
  500 in cases that should be 404/400/409.

**Schemas** (`src/schemas/*.py`) — mostly pure unit, no DB needed:
Full detail: [schemas.md](testing-crawler-reports/schemas.md).
- `ollama_scheme.parse_parameter_size` raises on malformed numeric strings
  (e.g. `"1.2.3B"`) and silently returns `0.0` for million-scale sizes
  (e.g. `"137M"` → a 137M-parameter model is labeled 0B).
- SQLModel `table=True` classes likely skip Pydantic validation on direct
  construction — verify whether `Vulnerability(cvss4_vector="garbage")`
  built directly (not via `VulnerabilityBase`) bypasses the CVSS validator
  and never computes `cvss4_score`. If so, this is the main finding in the
  whole package.
- One parametrized test across `SQLModel.metadata.tables` that every
  datetime column is `DateTime(timezone=True)` — several files carry
  comments warning about naive-timestamp bugs; this single test covers
  all of them at once.

**`DatabaseManager`** (`src/core/database_manager.py`) — integration, real PG.
Full detail: [database-manager.md](testing-crawler-reports/database-manager.md).
- (The `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` lines in `init_db` are
  known leftovers slated for removal/rework post-v1 — not worth testing,
  skip them.)
- Cascading deletes: deleting a `Project`/`Target`/`TestSession` correctly
  removes dependent `AttackVector`/`Vulnerability`/`AgentRun`/`AgentLog` rows
  in the right order (the code has explicit ordering comments noting
  `AttackVector` must go before `Vulnerability`/`AgentRun` — a regression
  here is a real FK-violation bug, not just a style issue).
- The `ARRAY(Integer)` ports column round-trips correctly.
- The partial index (`postgresql_where=...`) and any pgvector similarity
  query in `single_agent_vector_tools.py` actually return the expected rows
  against real data — this is the whole reason this suite needs real
  Postgres instead of mocks.
- `clear_model_references` only nulls `base_model_name`/`parsing_model_name`
  — it misses the four per-role model fields (orchestrator/scouting/
  pentesting/reporting), so a project can keep pointing at a model that was
  just deleted. Likely real bug.
- `delete_vulnerability` doesn't null or delete `AttackVector` rows whose
  `linked_vulnerability_id` points at it — either an FK violation or a
  dangling link, depending on whether that FK is real.

**Kali integration** (`src/core/kali_integration/*.py`) — unit, `fake_docker_client`.
Full detail: [kali-manager.md](testing-crawler-reports/kali-manager.md),
[kali-session-user-registry.md](testing-crawler-reports/kali-session-user-registry.md).
- `kali_manager.py`/`kali_session.py`: session lifecycle state transitions,
  timeout handling, cleanup-on-error paths — assert against the fake
  container's recorded calls (e.g. `stop`/`remove` actually invoked), not
  against the fake's own canned return value. Top finds: a failed
  `start()` on an exited container falls through to `existing_container.
  remove()` on `None` (AttributeError, not a clean rebuild);
  `prepare_nftables`'s egress scoping has no transaction — a failure after
  the OUTPUT chain is created leaves the container's traffic unrestricted
  (fail-open, not fail-closed); `_remove_from_registry` pops by key with
  no identity check, so a slow cleanup can delete a *different*,
  newly-opened session that reused the same name.
- `kali_registry.py`/`kali_user.py`: registry bookkeeping — a session is
  removed from the registry exactly once, concurrent-slot accounting matches
  `GLOBAL_MAX_CONCURRENT_AGENTS`/project settings. Top finds:
  `KaliUserRegistry.create_user` has no dedupe check, so calling it twice
  for one project registers every websocket hook twice; `KaliRegistry.
  get_manager` holds its lock across the whole Docker build, so a second
  project's `get_manager_if_exists`/`delete_manager` blocks for the
  entire duration of an unrelated project's container build.

### 1.4a Live container/tool-execution integration tests

Everything above mocks Docker and the LLM. This tier doesn't — it runs real
binaries against real, disposable targets, because that's the only way to
actually know whether e.g. `_parse_nmap_output` still matches real nmap
output, or whether `_ensure_ftp_session`'s passive/active fallback actually
works against a real FTP server. It's allowed to be slow; it is kept as its
own pytest marker and CI job (see §1.5) precisely so that slowness never
blocks the fast unit suite, while still running automatically on every push
so a regression here is never missed.

**One small, deliberate source change this tier needs**: `kali_manager.py`
hardcodes `image="kalilinux/kali-rolling:latest"` (line 540) with no way to
override it. Add an `image: str = "kalilinux/kali-rolling:latest"`
constructor/class parameter to `KaliManager` — default unchanged, so
production behavior is identical — so tests can point it at
`pentest_tools_image` instead. This is a testability seam, not a refactor of
the class's behavior, and should be its own tiny, reviewed commit before the
tests that depend on it.

**Tier 1 — session plumbing**, against `generic_container` (plain `alpine`,
no tools installed): real `open_session`/`run`/`switch_session`/
`close_session`/idle-sweep-timeout behavior from `create_terminal_tools`
and `kali_session.py`/`kali_manager.py` directly — the exact thing
`kali_session.py`'s long comment about read-window timing describes, which
is close to impossible to trust from a mock since it's about real timing
against a real process.

**Tier 2 — per-tool correctness**, against `pentest_tools_image` +
`docker_network`, through the *unmodified* real tool-factory functions
(only the container image and target hosts differ from production):

- **nmap**: scan `http_target`'s seeded open port and a seeded closed port
  through the real `create_pentest_tools` nmap tool; assert the parsed
  result correctly reports one open and one closed/filtered, with the right
  service name.
- **gobuster**: directory-brute `http_target`'s seeded path tree; assert
  seeded paths are found and an unseeded path is correctly absent (a false
  positive here is as much a bug as a missed one).
- **hydra**: brute-force `ssh_target`'s and `ftp_target`'s seeded weak
  account; assert the correct password is reported found, *and* a negative
  case (wordlist without the real password) correctly reports no match
  rather than a false positive.
- **searchsploit**: search/view/run against the real exploitdb database
  bundled in `pentest_tools_image`. Pin assertions to a fixed, stable,
  long-existing exploit-db ID rather than a live search-ranking string, so
  the test doesn't rot as the database updates; also assert a genuinely
  not-found search is handled, not just the happy path.
- **metasploit**: run one safe, non-exploitative module only —
  `auxiliary/scanner/portscan/tcp` against `http_target` — to prove the real
  integration and output parsing. Deliberately scoped away from launching an
  actual exploit/payload module even against our own disposable target; this
  is a safety choice, not a time-saving one, and should stay that way even
  if more coverage is tempting later.
- **FTP/SSH/telnet guided-session tools**: `_ensure_ftp_session`/
  `_send_ftp_passive` against `ftp_target`, covering *both* the passive and
  the active-mode-fallback path for real; `ssh_check_login`/`ssh_run`
  against `ssh_target` (correct password succeeds, wrong password is
  rejected, a real command's output is captured correctly); `telnet_probe`
  against `telnet_target`.

Every assertion in this tier checks a *specific* expected outcome (exact
ports, exact paths, exact pass/fail) against fixed seed data — never just
"the call didn't throw" — otherwise it's exactly the tautological-test
trap CLAUDE.md §2.1 warns about, just with a real container standing in for
the mock.

Throughout this whole section, LLM-backed steps inside the tool wrappers
(`_parse_output`, `_suggest_command_fix`, `_verify_claim_against_evidence`)
still use `fake_llm` — real tool execution, never a real Ollama call.

**Ollama integration** (`src/core/ollama_manager.py`, `src/services/ollama_service.py`) — unit, `fake_ollama_client`.
Full detail: [core-config-ollama-misc.md](testing-crawler-reports/core-config-ollama-misc.md).
- Error handling when the client raises/returns malformed data, model-list
  parsing, "recommended" filtering.
- `capabilities_from_show_info`'s context-window detection should be tested
  against a *real* `ollama.ShowResponse` object (not a hand-built dict) —
  this pins the `.modelinfo`/`model_info` alias contract the code's own
  comment says is fragile across `ollama` package versions.
- `config.py`'s `database_url`/`ollama_url` do no percent-encoding of
  credentials — a Postgres password containing `@`, `:`, or `/` silently
  corrupts the connection string. Real bug, pure-unit testable.

**Agent / orchestration layer** (`src/core/agent/**`) — this is the
highest-risk, most cross-cutting part of the backend (3,830 lines in
`agent_tools.py` alone, zero tests today) and splits into two genuinely
different testing jobs:

- **`agent_tools.py`'s pure helper functions** — unit, no mocking at all:
  `_safe_shell_word`/`_safe_join_args` (shell-injection/escaping — the
  single highest-value target in the file: feed it quotes, backticks, `;`,
  `$()`, newlines), `_expand_port_spec`, `_parse_nmap_output`,
  `_is_network_facing`/`_maybe_inject_nmap_pn`, `_ftp_data_connection_stalled`/
  `_ftp_active_mode_fallback`, `_clean_man_output`, `_find_binary_token`/
  `_extract_binary_name`, `_cap_raw_output`, `_looks_like_open_prompt`. Plain
  input → assertion tests, no fixtures needed, nothing to wait on.
- **`agent_tools.py`'s tool factories** (`create_kali_tool`,
  `create_pentest_tools`, `create_guided_session_tools`,
  `create_vulnerability_tool`, `create_terminal_tools`, `create_file_tools`,
  …) plus `agent.py` — unit, `fake_docker_client` + `fake_llm`: graph wiring
  and tool dispatch with a scripted fake LLM returning specific tool-call
  sequences, and a faked Kali session underneath for the ones that actually
  exec commands. Assert the right tool gets invoked with the right
  arguments and the resulting state update is correct, and that an
  unexpected/malformed LLM response is handled (not just the golden path).
  Whether each tool's own real-world behavior is *correct* (nmap really
  finds the port, FTP passive mode really falls back, …) is **not** this
  tier's job — that's §1.4a below, against real binaries and real
  disposable targets. Full detail on every tool/helper:
  [agent-tools.md](testing-crawler-reports/agent-tools.md) (18 numbered
  bugs/gaps, incl. every `^...$` validator being bypassable by a trailing
  `\n`, and uneven out-of-scope-port enforcement across tools).
- **`agent.py`/`run_registry.py`/`agent_checkpointer.py`** — unit,
  `fake_llm` + mocked checkpointer/run_registry state. Full detail:
  [agent-core-files.md](testing-crawler-reports/agent-core-files.md).
  Top finds: a possible approval bypass on resume (resuming with
  `input_data=None` while the checkpoint is paused on the `tools` node may
  run the gated tool without re-prompting — needs verification against the
  installed LangGraph version); `release_agent_slot` clamps the
  *per-project* count at 0 but releases the *global* semaphore
  unconditionally, so a double-release permanently raises the global cap.
- **`roles/agents/*.py` + `roles/common.py`** — unit, `fake_llm` + fake
  compiled graph. Full detail:
  [role-agents-graphs.md](testing-crawler-reports/role-agents-graphs.md).
  Top find: `run_graph_loop`'s default `check_done_mid_turn=True` means
  pentesting/scouting/reporting return right after the tools node sets
  `finish_summary`/`scouting_done`, *before* the agent node that would
  checkpoint it ever runs — so resuming a crashed run re-reads the stale
  `None` and repeats a turn it already finished. Also: scouting's
  "already proposed, don't repeat" dedup block is dead code — nothing
  ever writes to the buffer it reads from.
- **`roles/tools/*.py` + `roles/agents/*.py`** — a *different* kind of tool
  from the above: no Docker/Kali/pgvector involved at all, pure DB-state and
  sub-agent-orchestration glue, so unit tests here are `fake_db_manager` +
  `fake_llm` only, never Docker and never §1.4a. Each has a concrete,
  already-named bug-hunting target:
  - `pentesting_tools.py`'s `report_outcome` reuses `agent_tools.
    _require_tested`/`_verify_claim_against_evidence` (the same guard behind
    the "verify vulnerable outcomes against real evidence" fix) — test that
    a `"vulnerable"` outcome with no real supporting evidence is actually
    rejected, not just that a well-evidenced one is accepted.
  - `scouting_tools.py`'s `propose_attack_vector` is gated on `has_tested()`
    — test that proposing vectors before any real tool call in the run is
    rejected, not just that it's allowed after.
  - `single_agent_vector_tools.py`'s `start_attack_vector`
    (PENDING→TESTING) and `report_outcome` (resolves "whichever vector is
    current" with *no* `attack_vector_id` argument, unlike pentesting's
    version) — test it resolves to the actual current vector, and errors
    cleanly when none is current, since a silent wrong-vector resolution
    here would misattribute a result.
  - `orchestrator_tools.py`'s `_drain_sub_agent` (a sub-agent erroring or
    partially failing mid-drain) and the module's own documented race: it
    explicitly states that `dispatch_pentest_batch`/`run_scouting`
    (writers) and `request_report` (reader) in the same turn is "a genuine
    ordering hazard" meant to be rejected outright by `roles/common.py`'s
    guarded-tools-node — test that this specific rejection actually
    happens, since the module says it should but nothing currently proves
    it.
  - Full detail (incl. a dispatch-batch duplicate-vector race and a
    concurrency-slot leak if `persist_run_state` raises in a `finally`):
    [role-tools-modules.md](testing-crawler-reports/role-tools-modules.md).

**`agent_service.py`** — the largest service file (~1300 lines), unit,
mocked db_manager/kali_registry/ollama_manager/run_registry. Full detail:
[agent-service.md](testing-crawler-reports/agent-service.md). Top find:
the per-project "run claim" that prevents two concurrent starts isn't
released if anything between the claim and the function's own first `try`
raises (checkpoint delete, session creation, broadcast) — this permanently
locks the project out of starting any agent until the backend restarts,
and the file's own comments show this exact bug class was already hit
and fixed in one other place but not this one.

### 1.4b API integration tests (real DB, real HTTP, boundary-mocked)

Everything in §1.4 mocks `db_manager` entirely for service tests, and mocks
the whole service layer for router tests — so nothing anywhere actually
proves a request reaches the real database. This tier closes that gap: for
**every router** (every piece of functionality exposed to the dashboard),
at least one test drives the real FastAPI app end-to-end — real router →
real service → real `db_manager` against `pg_container` (the same
testcontainer as §1.4's `DatabaseManager` suite) — mocking only the three
things genuinely external to this app: the Docker SDK (`fake_docker_client`),
the Ollama client (`fake_ollama_client`), and the LLM (`fake_llm`). Nothing
else is patched: `kali_registry`/`kali_manager`/`ollama_manager`/
`agent_service`/`run_registry`/`agent_checkpointer` all run their real code
against the fake boundary, so a regression in any of those layers — not
just in the router's own code — fails one of these tests.

- `api_integration_client` fixture (new, `integration/api/conftest.py`) —
  `TestClient(app)` wired so the app's module-level singletons (`db_manager`,
  `kali_registry`, `kali_user_registry`, `ollama_manager`) point at
  `pg_container`'s `DatabaseManager` plus the §1.3 fake Docker/Ollama
  clients, instead of whatever `main.py` would otherwise reach for.
  Session-scoped Postgres, function-scoped DB state (truncate/rollback
  between tests) so tests don't leak into each other.
- One file per router, one test per endpoint-group minimum, each asserting
  against **real DB state after the call**, not just the response body:
  - `test_project_api.py` — create → `GET` reflects it from the real row;
    update settings persists; delete cascades to dependent `Target`/
    `TestSession` rows (the exact ordering §1.4's `DatabaseManager` suite
    already locks down, now proven reachable through the actual API a user
    hits).
  - `test_target_api.py` — create/update/delete through the API; the real
    port-range/IP validators (not a mock) reject an out-of-range port with
    the documented status code.
  - `test_kali_api.py` — start/stop a Kali session through the API against
    `fake_docker_client`; proves `kali_router → kali_service →
    kali_registry → kali_manager` end-to-end, including the registry
    bookkeeping bugs §1.4 already flagged (double `create_user`, lock
    scope) — if those get fixed in the unit tier but the router never
    actually calls the fixed path, this is what catches it.
  - `test_ollama_api.py` — list/pull/delete a model through the API against
    `fake_ollama_client`; `delete_model` must not call
    `clear_model_references` (a real DB write) when the fake client reports
    the Ollama-side delete failed.
  - `test_agent_api.py` — start/pause/resume/stop a run through the API
    against `fake_llm` + `fake_docker_client`; the per-project run-claim
    release bug and the resume-checkpoint bug from §1.4's agent-core
    section are exactly the class of regression that only shows up when
    `agent_router → agent_service → run_registry → agent_checkpointer` run
    together against a real DB, not mocked individually.
  - `test_vulnerability_api.py` — create/update/delete through the API; an
    update payload that tries to overwrite `found_in`/`created_at` is
    confirmed ignored **in the row actually persisted**, not just in a
    mocked service's return value.
  - `test_session_api.py` — create/delete through the API; deleting a
    `RUNNING` session is rejected against the real DB's own state, not a
    stubbed one.
  - `test_websocket_api.py` — `TestClient.websocket_connect` against `/ws`;
    a real event on one HTTP endpoint (e.g. creating a target) is confirmed
    to broadcast over the websocket to a connected client, proving the
    router → service → `ws_registry` wiring end-to-end.
- Runs in the same CI job as §1.4's `DatabaseManager` suite (§1.5) — it
  needs the same `pgvector/pgvector:pg16` testcontainer and nothing more,
  never real Docker/Ollama, so it doesn't belong in the slow `live_tools`
  job.
- This tier does **not** replace §1.4's router/service unit tests — those
  stay, and are where branch/edge-case coverage (every status code, every
  validation boundary) belongs, since enumerating all of that against a
  real container per case would slow the suite with no extra bug-finding
  power. This tier's job is narrower and non-negotiable: prove the wiring
  between layers is real, once per feature, so a future change that breaks
  how two layers actually fit together can't hide behind unit tests that
  mocked the seam away.

### 1.5 CI

`.github/workflows/backend-tests.yml`, two jobs so the live-tool tier's
deliberate slowness (§1.4a) never blocks the fast feedback loop, but both
still run on every push so a regression is never missed:

- **`backend-unit-tests`** (fast, default marker): checkout → set up Python
  via `uv` → `uv sync --group dev` → `uv run pytest --cov` (everything
  except the `live_tools` marker below — unit tests plus the
  `DatabaseManager` suite plus the §1.4b API-integration suite; all three
  only need the `pgvector/pgvector:pg16` testcontainer, never real
  Docker/Ollama). Runs on every push/PR.
- **`backend-tool-integration-tests`** (slow, `-m live_tools`): same setup,
  then `uv run pytest -m live_tools`, which builds `pentest_tools_image` and
  the target containers once per run and exercises §1.4a. Runs on every
  push/PR too (finding bugs and catching regressions matters more than
  keeping this job fast), just as a separate job so it doesn't gate the fast
  one. On failure, each test logs the exact tool invocation and its raw
  real output, so a CI failure is immediately actionable — "the wrapper
  broke" vs. "the installed nmap version's output format changed" are
  visibly different failures, not just a red X.

Docker is available by default on GitHub-hosted runners for both jobs; no
Kali or Ollama image is ever pulled — only `pgvector/pgvector:pg16`
(testcontainers), a plain `alpine`, and the custom images under
`backend/tests/docker/`.

---

## 2. Frontend (`dashboard/`)

### 2.1 Tooling (dev dependencies, added to `package.json`)

- `vitest` + `@vitest/coverage-v8` — test runner, reuses the existing Vite
  config/aliases.
- `@vue/test-utils` — component mounting.
- `jsdom` — DOM environment for Vitest.
- `@pinia/testing` — `createTestingPinia()` for store-dependent components.

`vite.config.ts` gets a `test` block (`environment: "jsdom"`, `globals:
true`); no separate config file needed since `@` alias is already defined
there.

### 2.2 Layout

Co-located `*.spec.ts` next to the file under test (standard Vue convention,
keeps tests moving with the file on a rename/move):

```
dashboard/src/components/HistoryPage/historyUtils.spec.ts
dashboard/src/components/tools.spec.ts
dashboard/src/store/momos_store.spec.ts
dashboard/src/websockets/websocket_client.spec.ts
dashboard/src/components/OverviewPage/AgentRunButton.spec.ts
... etc.
```

### 2.3 What to test, by module — and why

**Pure logic** (no component mounting needed). Full detail:
[frontend-store-websocket-tools-ts.md](testing-crawler-reports/frontend-store-websocket-tools-ts.md).
- `historyUtils.ts`: `formatDateTime` null/undefined/invalid-string → `"—"`;
  `formatDuration` boundary at exactly 60s (currently branches on
  `totalMinutes === 0`, so 59s and 60s must be checked), negative input
  clamped to 0. `formatDateTime("not-a-date")` currently returns the
  literal string `"Invalid Date"` instead of `"—"` — the header comment
  claims this is guarded, but only falsy input actually is. Real bug.
- `tools.ts`'s `AIModelsManager`: `getModelsByFamily` grouping;
  `getRecommendedAgentModels`/`getRecommendedParsingModels` filtering.
  Confirmed real bug: `refreshInstalledModels` *wipes* `installed_models`
  to `[]` on an API error, while the sibling `refreshDownloadableModels`
  *preserves* its previous value on error — the two are inconsistent, and
  a transient failure makes `isInstalled()` return false for every model.
- `websocket_client.ts`: **has no reconnect logic at all** — no `onclose`/
  `onerror` handler after the initial connect, so a dropped connection
  never recovers and `active_socket` keeps pointing at a dead socket.
  Also: a hook that throws escapes the `async forEach` dispatch as an
  unhandled rejection rather than being caught/logged.
- `types.ts`'s `isAddressValid`: accepts out-of-range IPv4 like
  `"256.0.0.1"`/`"999.999.999.999"` because they fall through to the
  generic `domainPattern` check. Real bug if this validates IP fields (it
  does, in `TargetSettingsDialog.vue`).
- `momos_store.ts`: getters/actions in isolation (mock the generated API
  client module), especially any derived state and any action with
  conditional branches. Confirmed real bug: `updateTarget` with an unknown
  target id does `this.targets[-1] = target` (silently sets a `"-1"`
  array property, adds nothing) instead of erroring. Also: `loadQueue`
  called twice duplicates both queue entries and their websocket hooks
  (no dedupe), and `deleteProject`/`deleteTarget` leave stale entries
  behind in `sessions`/`running_targets`/`attack_vectors`/`session_detail`.

**Components** (`@vue/test-utils` + `createTestingPinia` + mocked
`src/api` module + mocked `WebSocket` where relevant):
- **`OverviewPage/*`** (`AgentRunButton.vue`, `UserConsole.vue`,
  `AgentLogs.vue`, `AttackVectors.vue`, `Targets.vue`,
  `TargetSettingsDialog.vue`) — the largest, most stateful components in
  the frontend (489–954 lines each) and the most likely to have real
  interaction bugs. Full detail:
  [frontend-overview-page.md](testing-crawler-reports/frontend-overview-page.md).
  Top finds: `AgentRunButton.vue` and `AgentLogs.vue` register websocket
  hooks in `onMounted` but never remove them in `onUnmounted` — each
  remount leaks another handler that keeps writing to component state
  (`UserConsole.vue` does this correctly, so it's the reference pattern);
  `UserConsole.createNewKaliUser`'s failure path never clears its loading
  flag, so a failed connect shows "connecting…" forever;
  `TargetSettingsDialog`'s invalid-port UI flag is unreachable because
  `updatePorts` already silently strips invalid ports before the
  validator ever sees them.
- **`ProjectSettingsPage/*`** — full detail:
  [frontend-project-settings-page.md](testing-crawler-reports/frontend-project-settings-page.md).
  Top find: `load_settings` doesn't check that the project id is still
  current after its `await` — switching projects while a fetch is in
  flight can autosave project A's data under project B's id. Also:
  `ToolsPickerDialog`'s default-enabled tool list is hand-mirrored from
  `backend/src/core/tool_groups.py` with no shared source of truth, and a
  `ModelPickerDialog` completion watcher is created outside `setup()`, so
  it isn't torn down on unmount and can fire into a dead component.
- **`Settings/*`** — full detail:
  [frontend-settings-components.md](testing-crawler-reports/frontend-settings-components.md).
  Top find: `AIBox.vue`'s delete flow only handles HTTP 200 — any other
  status (including a network error) shows no toast, no error, nothing;
  the user has no way to know the delete didn't happen.
- **`MainPage/*`, `App.vue`, `AppHeader.vue`** — full detail:
  [frontend-mainpage-app-shell.md](testing-crawler-reports/frontend-mainpage-app-shell.md).
  Top find: `ToolsBar`'s Kali-status fetch has no project-id check on its
  response, so switching projects while a request is in flight can paint
  the wrong project's container status; its websocket hooks have the same
  remount-leak pattern as OverviewPage's.
- **`reusable/*`** (`Dialog.vue`, `Tooltip.vue`, `HoverMenu.vue`,
  `ContextUsageRing.vue`, `LogEntryList.vue`) — full detail:
  [frontend-reusable-components.md](testing-crawler-reports/frontend-reusable-components.md).
  Top find: `HoverMenu` and `Tooltip` share a copy-pasted `parsePixels`
  helper that misparses any non-`px` CSS unit (e.g. `"20rem"` is read as
  `20`), so both components' viewport-clamp math is wrong for rem-based
  sizing.
- **`Vulnerabilities/*`** — crawled in full; several concrete bug
  candidates, not just coverage gaps:
  - `VulnerabilityCard.vue` renders a missing/null `cvss4_score` as `"0.0"`
    (`(cvss4_score ?? 0).toFixed(1)`) instead of a no-score state — test
    null/undefined/0/9.8 and decide if `"0.0"` is actually intended.
  - `VulnerabilityEditDialog.vue`'s severity radios are all `disabled` with
    a tooltip claiming severity is "locked by vector" — but the vector
    field *is* editable right there, and the save body never sends
    severity/score at all. Test that severity truly never changes via this
    dialog, and flag the "locked by vector" copy as misleading given the
    vector can be edited in the same form.
  - `Vulnerabilities.vue`'s `targetFilter`/`modelFilter`/date-range filters
    are never reset when `store.openedProject` changes — test: pick a
    target in project A, switch to project B (which doesn't have that
    target), expect an empty list with no visible reason why. Real bug.
  - `loadVulnerabilities` has no request cancellation or project-id check —
    test: start loading project A, switch to project B, have B's request
    resolve first then A's resolve after — A's (stale) data currently wins
    and overwrites B's. Real race, needs a controllable-promise mock.
  - A `{ error }` API response is swallowed into `result.data ?? []`, so a
    backend failure shows the same empty state as "no vulnerabilities,"
    with no error surfaced — test and decide if that's acceptable.
  - Inconsistent trimming on save: `cvss4_vector` is trimmed before send,
    `name`/`proof_of_concept` are not — test `"  foo  "` for name and pin
    down which behavior is intended.
  - No CVSS v4 vector format validation at all — any non-empty string
    (including `"abc"`) is accepted and sent; test this so the gap is
    visible and becomes the test that changes if validation is ever added.
  - `proof_of_concept` is LLM-generated content rendered into the DOM —
    test that `<img onerror>`/`<script>` content renders as literal text
    (Vue's default escaping) and creates no DOM nodes; this is a real
    security-regression test, not boilerplate.
  - Delete/edit flows: double-click while a request is in-flight sends only
    one request; the loading flag resets in `finally` on both success and
    failure; a failed delete/save keeps the dialog open and shows an error
    toast rather than silently closing.
  - Name filter is case-insensitive substring, target filter is by id (not
    name — two same-named targets must not collide), model filter is exact
    match (not substring — `"gpt-4"` must not match `"gpt-4o"`), date range
    compares `created_at.slice(0, 10)` as a string (test inclusive
    boundaries; the code's own comment admits timezone issues, so pin
    current behavior rather than assert timezone-correctness).
  - Testability blockers: filter/sort/validation logic (`filteredVulnerabilities`,
    `distinctModels`, `isValid`) is inline and unexported — only reachable
    by mounting; extracting to a `.ts` module would make it pure-unit-testable.
    Mounting needs `useI18n`, `vue3-toastify`, the `@/api` functions, and
    the Pinia store (`createTestingPinia` covers the store). `Dialog.vue`
    is used by the card/dialog and wasn't itself crawled yet — check its
    teleport behavior before relying on `attachTo`.
- **`HistoryPage/*`** — full detail:
  [frontend-history-page.md](testing-crawler-reports/frontend-history-page.md).
  Top find: `SessionDetail.vue`'s `loadVectors` reads `result.data ?? []`
  and never checks `result.error`, so an API failure silently renders the
  same empty state as "no attack vectors" instead of the error view that
  the rest of the component's error handling expects.

### 2.4 CI

Add a `frontend-tests` job to the same workflow (or a second workflow file):
checkout → `yarn install --frozen-lockfile` → `yarn vitest run --coverage` →
`yarn type-check` (already exists as `vue-tsc --build`, just not run in CI
today).

---

## 3. Delegation plan (CLAUDE.md §4)

Phase 0 must land and be verified (tests actually run, green on a trivial
case) before any later phase starts, since every later subtask depends on
the tooling it installs. Phases 1–4 are independent of each other once 0 is
done and can run in parallel.

| Phase | Subtask | Difficulty | Model |
|---|---|---|---|
| 0 | Add backend dev deps (`pyproject.toml`), scaffold `backend/tests/conftest.py` fixture stubs, `pytest.ini`/pyproject `[tool.pytest]` config | Mechanical | **Haiku** |
| 0 | Add frontend dev deps (`package.json`), `vite.config.ts` test block, one trivial passing spec to prove the runner works | Mechanical | **Haiku** |
| 1 | `historyUtils.spec.ts`, simple passthrough service tests (`project_service.py`, `kali_service.get_client`), schema field-validation tests | Easy | **Haiku** |
| 2 | `target_service.py`/`vulnerability_service.py`/`test_session_service.py` validation-logic tests (edge cases above); router status-code-mapping tests across all routers | Real logic | **Sonnet** |
| 2 | `tools.ts` `AIModelsManager`, `websocket_client.ts`, `momos_store.ts` tests | Real logic | **Sonnet** |
| 2 | Component tests: `TargetSettingsDialog.vue`, `Vulnerabilities/*`, `HistoryPage/*` | Real logic | **Sonnet** |
| 2 | `agent_tools.py` pure helper functions (`_safe_shell_word`/`_safe_join_args` injection cases, `_expand_port_spec`, `_parse_nmap_output`, nmap/FTP heuristics, etc.) — no mocking, doesn't depend on any Phase-3 fixture | Real logic, adversarial-input-heavy (shell escaping) | **Sonnet** |
| 3 | `DatabaseManager` integration suite (testcontainers wiring, cascade deletes, migration idempotency, pgvector/partial-index behavior) | Cross-cutting, high-risk (real DB, ordering-sensitive) | **Sonnet, high effort** — written step-by-step instructions first, since getting the fixture/container lifecycle wrong silently makes every test in the suite meaningless |
| 3 | `kali_manager`/`kali_session`/`kali_registry`/`kali_user` tests (mocked Docker; lifecycle, timeouts, concurrency accounting) | Cross-cutting, ambiguous mocking surface | **Sonnet, high effort** |
| 3 | `agent.py`/`roles/agents/*`/`roles/tools/*` + `agent_tools.py`'s tool-factory functions (mocked Docker + mocked LLM; graph wiring, tool dispatch, malformed-response handling) | Highest risk, largest/most ambiguous surface in the repo | **Sonnet, high effort** |
| 3 | §1.4a live-tool tier: `KaliManager` image-override seam, `pentest-tools.Dockerfile` + target-container Dockerfiles/seed data, `docker_network`/`generic_container`/`pentest_tools_image` fixtures, and the per-tool test files (nmap/gobuster/hydra/searchsploit/metasploit/FTP/SSH/telnet/terminal-session) | New infra, safety-sensitive (hydra/metasploit scope, seeded credentials), cross-cutting with Phase-3's Kali suite | **Sonnet, high effort** — give it this plan's §1.4a verbatim plus the explicit per-tool target/assertion list above; the safety scoping (e.g. metasploit limited to one auxiliary module) is a decision already made here, not one to leave open to the subagent |
| 3 | §1.4b `api_integration_client` fixture + `test_project_api.py`/`test_target_api.py`/`test_vulnerability_api.py`/`test_session_api.py` | New fixture infra wiring real app singletons to `pg_container`, but CRUD-shaped once the fixture exists | **Sonnet** |
| 3 | §1.4b `test_kali_api.py`/`test_ollama_api.py`/`test_agent_api.py`/`test_websocket_api.py` | Cross-cutting — exercises Phase-3's Kali/agent/ollama real code against the fixture's fake boundary, so bugs in either side can surface here | **Sonnet, high effort** — give it this plan's §1.4b verbatim plus the §1.4/§1.4a bug list for Kali/agent/ollama, since these tests are partly meant to re-prove those findings through the real API path |
| 4 | `ollama_manager.py`/`ollama_service.py` tests (mocked client) | Real logic, smaller surface than Kali/agent | **Sonnet** |
| 4 | Component tests: `AgentRunButton.vue`, `ProjectSettingsPage.vue`, `UserConsole.vue` | Real logic, large but not cross-cutting | **Sonnet** |
| 5 | CI workflow(s) wiring both suites, including the two-job split in §1.5 | Mechanical once both suites run locally | **Haiku** |
| 6 (final) | Adversarial audit of every test file written for this plan (§1.4/§1.4a/§1.4b/§2.3 all included) — a fresh agent that wrote none of them checks each one for exactly the shortcut CLAUDE.md §2.1 rules out: an assertion against a mock's own scripted return value with nothing real behind it, a weakened assertion quietly matching whatever the code already does instead of the documented target behavior, an overly broad `try`/`except` that would swallow the real failure, or a "bug-hunting target" from this plan that got reported as passing without the test actually being capable of failing | Cross-cutting, adversarial, and the whole point is that it must NOT be done by (or trust the self-report of) whoever wrote the test being checked — an agent handed its own hypothesis tends to return it confirmed | **Sonnet, high effort** — hand it this plan in full plus the exact list of test files to walk, and tell it explicitly to re-run every test against a deliberately-reintroduced bug (same spirit as the §1.4a sanity check below) wherever that's cheap, not just read the assertions and judge them by eye |

No subtask here looks like it needs Opus; if one of the Sonnet-high-effort
items (most likely §1.4a, §1.4b's second row, the agent/graph suite, or
Phase 6's audit) turns out to need it once started, I'll flag that
specifically rather than self-assign it (CLAUDE.md §4.1).

Phase 6 runs once, after every other phase's tests are written (not
per-phase) — auditing a trickle of individual files as they land would let
an early shortcut set the pattern for later ones before anyone catches it;
one pass at the end can compare files against each other as well as
against the plan.

## 4. Definition of done

- `uv run pytest -m "not live_tools"` and `yarn vitest run` both pass
  locally with no Kali/Ollama container running; `uv run pytest -m
  live_tools` passes locally against the real containers described in
  §1.4a, as its own single command a dev can re-run on demand to check for
  a regression without waiting on the fast suite.
- CI is green on a PR touching both repos, across both backend jobs
  described in §1.5.
- Every router has at least one §1.4b test exercising it through the real
  app against the real `pg_container` DB — i.e. every piece of backend
  functionality reachable from the dashboard has an integration test, not
  just mocked unit coverage.
- Every test in §1.4/§1.4a/§1.4b/§2.3 marked as a "bug-hunting target"
  either passes because the behavior is already correct, or fails and the
  failure is reported as a real bug found — not quietly adjusted to match
  whatever the code currently does.
- As a sanity check during implementation: deliberately reintroducing a
  known-bad change (e.g. loosening `_safe_shell_word`'s escaping, or
  breaking `_ensure_ftp_session`'s passive-mode fallback) makes the
  corresponding §1.4a test fail — proving the live-tool tier actually
  catches the class of bug it exists for, not just the happy path.
- Phase 6's adversarial audit has run against every test file written for
  this plan and come back clean — no tautological test, no silently
  weakened assertion, no reported "bug" that was actually just the test
  being unable to fail. Anything the audit does find gets fixed (or, if a
  finding is itself disputed, resolved explicitly) before this plan counts
  as done — it isn't a FYI pass, it's a gate, since these tests are meant
  to hold for the rest of this project's development.
