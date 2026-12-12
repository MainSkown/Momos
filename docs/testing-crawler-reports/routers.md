# Crawler report: `backend/src/routers/*.py`

Scope: project_router.py, target_router.py, websocket_router.py, kali_router.py, ollama_router.py, agent_router.py, vulnerability_router.py, session_router.py, __init__.py, plus utils/exceptions.py and the service, DB-manager, and main.py code they call. Read-only; no files written.

Key takeaways:
- Typed-exception mapping is correct in agent_router (all six typed exceptions) and session_router (SessionDoesNotExist -> 404, SessionIsRunning -> 409). These are the reference patterns.
- Real gaps, all returning generic 500 where a 4xx is meant:
  - target PUT: "Target does not exist" ValueError and bad IPv4/IPv6 ValueError -> 500 (should be 404 / 400).
  - target POST: unknown project (FK violation) and malformed project_id -> 500 (should be 404 / 400).
  - ollama POST /ollama/model: already-downloading/queued and already-downloaded ValueError -> 500 (should be 409).
  - project GET settings and PUT settings: unknown project -> IntegrityError -> 500 (should be 404). PUT's pre-check call to get_project_settings sits outside any try, so a failure there is a bare FastAPI 500.
- Silent success where a 404 might be wanted: DELETE project, DELETE target, DELETE vulnerability return 204 for nonexistent ids. GET project/agent/vulnerability/session lists return [] for unknown projects.
- Websocket /client raises HTTPException inside a websocket route, which does not produce an HTTP response. Assert connection-close behaviour, not a status code.

---

### project_router.py
- GET /projects (all_projects): service = ProjectService.get_projects (DB errors only). Test: DB error -> 500; happy path returns list. The catch-all does not log.
- POST /project (create_project): service = ProjectService.add_project (DB errors only). Test: error -> 500; happy path passes name/base_model_name/parsing_model_name. Pin that POST does NOT validate installed models, while PUT does (inconsistency).
- GET /project/{id}/settings: service = db_manager.get_project_settings with create_new=True. Unknown project inserts a settings row, FK violation -> 500. Test: error -> 500; pin unknown project -> 500 (not 404).
- PUT /project/{id}/settings: pre-check outside try, then Ollama model list (inside try), then is_project_running, then update (inside try). Tests:
  - URL id != body id -> 400.
  - allow_install_packages without allow_shell -> 400.
  - pipeline_mode not in PIPELINE_MODE_IDS -> 400.
  - pipeline_mode change while running -> 400; while idle -> OK.
  - unknown tool group -> 400.
  - model not installed (base or parsing) -> 400; empty values skip the check.
  - get_models_list raises -> 500 "Could not verify installed models".
  - update raises -> 500.
  - happy path 200.
  - pre-check get_project_settings raises -> bare 500 (no JSON detail).
- DELETE /project/{id}: service = ProjectService.delete_project, no existence check. Test: unknown -> 204 (pin); error -> 500.

### target_router.py
- GET /project/{id}/targets: DB only. Test: error -> 500; happy path list; unknown project -> [] (pin).
- POST /project/{id}/target: uuid.UUID(project_id) may raise ValueError; FK violation for unknown project. Both -> generic 500 today. Test: malformed id -> 500 today (candidate 400/422); unknown project -> 500 today (should be 404); happy path 200.
- DELETE /target/{id}: no existence check. Test: unknown -> 204 (pin); error -> 500.
- PUT /target/{id}: service raises ValueError for bad port (FastAPI's ValidPort likely catches this first, 422), bad IPv4, bad IPv6, and missing target. Router maps all to 500. Test: bad IPv4/IPv6 -> 500 today (assert 400); missing target -> 500 today (assert 404); happy path 200 with no body. Target(**...) is built outside try.

### websocket_router.py
- WS /client: service = ws_registry.connect. Test: connect raises -> connection closes (assert close, not HTTP 500); happy path returns normally.
- GET /_internal/ws-types: always 501. Test: 501 plus OpenAPI includes WebsocketTrafficSchema. Keep small.

### kali_router.py
- GET /kali_client/{client_id}: get_client returns None -> 404; active -> 200 pending=False; pending -> 200 pending=True; registry raises -> 500. Reference pattern for the others.
- GET /project/{id}/kali_client: get_client_for_project None -> 404; tuple -> 200 with pending flag; raises -> 500.
- GET /project/{id}/kali_client/sessions: no active user -> 200 []; list_sessions raises -> 500; happy path maps name/user.
- POST /project/{id}/kali_client: create_user errors -> 500 "Could not create client" (no typed exception); happy path 200 with client_id.
- GET /project/{id}/kali/status: never 404. No build/manager -> active=false, building=false, stage/target null. Build in progress -> building=true with stage/target. Raises -> 500.

### ollama_router.py
- GET /ollama/models: get_models_list raises RuntimeError -> 500; happy path 200.
- POST /ollama/model: download_model raises ValueError for already-queued/downloading AND already-downloaded -> both 500 today (should be 409). get_models_list failure -> 500 (correct). Happy path 202 with pending body and download_model called with name.
- DELETE /ollama/model: delete_model errors -> 500 (no logging); happy path 200 and clear_model_references called with name.
- GET /ollama/downloadable_models: reads request.app.state.ollama_models. Lifespan skipped in TestClient -> AttributeError -> 500. Set state manually in test.
- GET /ollama/download_queue: no error path. Test shape of current/queue from class state.

### agent_router.py
- POST .../agent/start: maps ProjectDoesNotExist and TargetDoesNotExist -> 404; DurationNotDefined -> 400; ModelNotSelected and ModelNotInstalled -> 400; AgentAlreadyRunning -> 409 (same target or other target in project); other -> 500. Test each typed exception -> mapped status with detail == str(e); generic -> 500; happy path 200 with null body.
- POST .../agent/pause: owned-target check -> 404; other -> 500; happy path 200. Pin no-op on non-running target (200, not 409).
- POST .../agent/finish: same typed exceptions via owned-target check; other -> 500; happy path 200.
- GET /project/{id}/agent_logs: DB only; unknown project -> [] (pin); error -> 500.
- GET /project/{id}/agent/running: no try; mock is_project_running and get_running_target. Nothing running -> running=false, target_id null; running -> running=true with target id.
- GET .../agent/run: owned-target -> 404; other -> 500; no run -> 200 null; happy path body.
- GET .../agent/pending_interrupt: owned-target -> 404; other -> 500; None -> 200 null; list -> {tool_calls}.
- GET .../agent/pending_interrupts: owned-target -> 404; other -> 500; empty -> []; multiple -> agent_run_id preserved.
- GET .../agent/run_tree: owned-target -> 404; other -> 500; happy path list.
- GET .../attack_vectors: owned-target -> 404; other -> 500; happy path list.

### vulnerability_router.py
- GET /project/{id}/vulnerabilities: DB only; unknown project -> [] (pin); error -> 500.
- PUT /vulnerability/{id}: ValueError (missing vulnerability) -> 404. Broad mapping: a ValueError from elsewhere would also become 404, so assert the detail text. Also pydantic ValidationError is a ValueError subclass (would map to 404, should be 422; mostly unreachable since body is validated first). Happy path: found_in, related_to_project, found_by_model, created_at preserved from existing row.
- DELETE /vulnerability/{id}: no existence check; unknown -> 204 (pin); error -> 500.

### session_router.py
- GET /project/{id}/sessions: DB only; unknown project -> [] (pin); error -> 500; outcome/target_id filters passed through.
- GET /session/{id}: SessionDoesNotExist -> 404 (detail == str(e)); other -> 500; happy path with vector_counts and vulnerability_count.
- GET /session/{id}/attack_vectors: missing -> 404; other -> 500; happy path list.
- GET /session/{id}/runs: missing -> 404; other -> 500; tuple-to-SessionRunOption conversion (agent_run_id stringified, role nullable).
- GET /session/{id}/logs: missing -> 404; other -> 500; happy path items/total/offset; router passes role, agent_run_id, type->log_type, q, limit, offset, from_end; from_end=true returns service's effective_offset. limit/offset unbounded at router: negative or huge values reach DB unchecked; test behaviour and decide whether 422 is wanted.
- DELETE /session/{id}: missing -> 404; RUNNING -> 409 (detail == str(e)); other -> 500; happy path 204. Note PAUSED sessions are deletable (service-level question); pin current rule.

---

### Testability blockers
1. Import-time DB connection: src/core/database_manager.py ends with db_manager = DatabaseManager(settings.database_url). __init__ runs create_engine and init_db(), which executes CREATE EXTENSION vector, create_all, and ALTER TABLE statements against live Postgres. Every router imports src.services, which imports this module, so importing any router or main.py needs reachable Postgres. Tests must stub src.core.database_manager before the first import, and patch the db_manager references inside src/services/*.py (they bind the name at import).
2. Import-time settings: src/core/config.py runs settings = Settings() at import. POSTGRES_USER/PASSWORD/DB/HOST, OLLAMA_HOST, OLLAMA_PORT are required and read from .env in the CWD. Missing env -> ValidationError at import.
3. Other import-time singletons: ollama_manager = OllamaManager() creates an AsyncClient (no network call, but a side effect). kali_registry, kali_user_registry, ws_registry are also instantiated at import. Their constructors were not read, so real connections are unverified.
4. Lifespan does real I/O: main.py lifespan calls export_json_schema(Path("models.schema.json")), which WRITES a file into the CWD; setup_checkpointer() opens an AsyncConnectionPool to Postgres; db_manager.mark_orphaned_sessions_aborted() performs DB writes. Use TestClient(app) WITHOUT the with block to skip lifespan, and set app.state.ollama_models manually for the downloadable_models test.
5. Websocket route: not a blocker, but tests must assert connection-close semantics rather than an HTTP status.
