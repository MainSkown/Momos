# Crawler report: `backend/src/core/database_manager.py`

Read: all 900 lines of `/home/mainskown/Pulpit/Coding/Momos/backend/src/core/database_manager.py` (line 900 is the module singleton). The schema files under `src/schemas/` were not read, so FK declarations below are inferred from this file's comments and raw SQL — verify the real FKs before writing the ordering tests.

Leftovers seen and deliberately not targeted: the `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` lines (49-67, 77-104, 107-115, 172-174 are non-IF variants, 197-198, 209-216, 228-230) — no targeted tests recommended for these in general. Other DDL in the same block (line 125 DROP severity and line 137 SET NOT NULL) is covered under `init_db` below because it is a distinct behavior.

## init_db (lines 34-255)

- **Idempotent re-run.** Calling `init_db()` a second time on an already-initialized DB raises nothing and leaves the schema unchanged. Why: the `ALTER TYPE ... IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, and the agentrun id-guard must be safe on every app restart. Tier: needs real Postgres+pgvector (CREATE EXTENSION vector, native enum ALTER TYPE, partial unique index, gen_random_uuid).
- **agentrun one-time PK migration (lines 166-191).** Seed a DB with the old-shape `agentrun` table (target_id PK, no id/role) plus rows. After init_db: every row has a non-null UUID id and role='single_agent', the PK is `id`, and the `agentrun_single_agent_per_target` partial unique index exists. A second run is a no-op. Why: this is the only data-rewriting step in the file; a bug here loses or duplicates run history on upgrade. Tier: needs real Postgres (DROP CONSTRAINT agentrun_pkey, gen_random_uuid(), partial index WHERE clause).
- **Fresh-DB path skips the migration branch.** On a brand-new DB, the `"id" not in existing_columns` branch does not execute. Tier: needs real Postgres (create_all shape must be checked against the live catalog).
- **Fail-loud on NULL cvss4_vector (line 137).** Seed a vulnerability row with NULL cvss4_vector on an existing table, then expect init_db to raise. Because `conn.commit()` at line 138 is never reached, the whole block (including the line 125 DROP COLUMN severity) must roll back. Why: the comment states the failure is intentional. A regression that swallows it would let the DB silently diverge from the model. Tier: needs real Postgres (transactional DDL rollback).
- **Enum label present (line 152).** After init_db, `agentrunstate` contains 'FAILED', and persisting an AgentRun with FAILED state succeeds. Why: without it the write raises InvalidTextRepresentation. Tier: needs real Postgres. SQLite stores the enum as VARCHAR and cannot reproduce the failure.
- **pgvector absence is loud.** If the `vector` extension is unavailable or the role lacks privilege, construction fails rather than continuing. Tier: needs real Postgres in two configurations.

## get_session (lines 257-259)

- Yields a Session bound to self.engine, and the session closes once the generator is exhausted. Why: this is a FastAPI dependency, so a missing close leaks connections. Tier: mocked dependency (stub engine). Requires bypassing __init__ (see blockers).

## get_all / add_to_database (lines 262-273)

- `add_to_database` returns an instance whose PK and server-populated fields are set (post-refresh), and attributes can be read after the session closes without DetachedInstanceError. Why: refresh is what makes the returned object usable. Tier: SQLite is fine for ORM behavior. Needs real Postgres if the model's created_at uses `server_default=now()`.
- Inserting a duplicate PK raises IntegrityError to the caller rather than being swallowed. Tier: SQLite is fine.
- `get_all(model)` returns [] for an empty table and every row otherwise. Low value; smoke only.

## Projects (lines 276-292)

- `get_project` with a valid string, a UUID object, and a nonexistent id returns the project, the same project, and None. Tier: SQLite is fine.
- `get_project("not-a-uuid")` raises ValueError from `_parse_uuid` before any DB call. Tier: pure unit (but see blockers: constructing the instance needs a DB today).

## _parse_uuid (lines 282-285)

- str input is parsed; UUID input is returned as-is; malformed string raises ValueError. Why: every public method funnels through this. Tier: pure unit.
- Non-str, non-UUID input (e.g. int) raises AttributeError from `uuid.UUID`, not a clean TypeError. Pin the behavior or wrap it. Tier: pure unit.

## Project settings (lines 295-337)

- `get_project_settings(create_new=True)` on a project with no settings creates a row with factory defaults. A second call returns the same row, not a duplicate. Tier: SQLite is fine for logic.
- `get_project_settings(create_new=False)` on a missing row returns None and inserts nothing. Tier: SQLite is fine.
- `get_project_settings(create_new=True)` for a nonexistent project id. If ProjectSettings.project_id has a real FK, this raises IntegrityError; otherwise it creates an orphan row. Why: orphan settings rows. Tier: needs real Postgres. SQLite does not enforce FKs unless PRAGMA foreign_keys=ON.
- Race: two concurrent `create_new=True` calls for the same project. The check-then-insert has no ON CONFLICT, so one caller should get an IntegrityError on the PK. Test whether that surfaces as a 500 or is handled. Tier: needs real Postgres with two connections. SQLite serializes writes and won't reproduce it.
- `update_project_settings` (merge) persists changed fields. A stale detached copy overwrites newer fields (last-write-wins). Tier: SQLite is fine for merge semantics. Needs real Postgres for a true concurrent lost-update.
- `clear_model_references` nulls base_model_name and parsing_model_name to "" (not None) for every matching project, and leaves other projects alone. Tier: SQLite is fine.
- **Suspected defect.** `clear_model_references` only touches base_model_name and parsing_model_name. The four role model fields added in init_db (orchestrator/scouting/pentesting/reporting_model_name) are not cleared, so a project can keep pointing at a deleted Ollama model through a role field. Test: a project whose scouting_model_name equals the deleted model should have that field cleared. Expect this to fail today. Tier: SQLite is fine.

## delete_project (lines 339-356)

- Ordering test: a fully populated project with every entity type. Include AttackVector rows that reference Vulnerability (linked_vulnerability_id), AgentRun (discovered_by_run_id, assigned_run_id), and AgentRun parent_run_id self-references. Assert no IntegrityError and all rows gone. Why: the comments say AttackVector must go before Vulnerability and AgentRun; a reorder would produce an FK violation. Tier: needs real Postgres for FK enforcement. SQLite with PRAGMA foreign_keys=ON is a cheaper approximation for ordering, but not for the self-referential bulk delete.
- Scoping: deleting project A leaves project B's rows (targets, vulnerabilities, runs, logs) intact. Tier: SQLite is fine.
- Nonexistent id: no error. Tier: SQLite is fine.

## Targets (lines 359-399)

- `get_all_targets_in_project` returns only that project's targets. `get_target` returns None for a missing id. Tier: SQLite is fine.
- `update_target` merge persists changes and returns a refreshed object. Tier: SQLite is fine.
- `delete_target` ordering: with vectors that link to vulnerabilities found in the target, the vectors must go first (lines 377-382). Test: no FK error, and sibling targets' vulnerabilities, runs, and logs survive. Tier: needs real Postgres for FK enforcement.
- Open question: `delete_target` deletes durable Vulnerability rows (found_in), but `delete_test_session` explicitly preserves them. Confirm this is intentional and pin it with a test.

## Vulnerabilities (lines 402-447)

- `get_all_vulnerabilities_in_project` filters on related_to_project, and `get_all_vulnerabilities_in_target` filters on found_in. A vuln with different project and target values appears in the correct list only. Tier: SQLite is fine.
- `update_vulnerability` merge and `get_vulnerability` (missing returns None). Tier: SQLite is fine.
- **Suspected defect.** `delete_vulnerability` does not null out or delete AttackVector rows whose linked_vulnerability_id points at it. If the FK is real this raises IntegrityError; if not, it leaves a dangling link. Test the expected behavior, which should be decided first. Tier: needs real Postgres to see FK behavior.

## Agent logs (lines 450-482)

- `get_all_agent_logs_in_project` and `get_agent_logs_for_run` return rows ordered ascending by created_at across runs, and a single run's logs are not mixed with another run's. Tier: SQLite is fine.
- `raw_output` round-trips intact in `get_agent_logs_for_run`, including a large multi-MB payload. Tier: SQLite is fine.
- Ties on created_at have no tiebreaker. Test stability is weak here. Tier: real Postgres to see realistic ordering.

## Agent runs (lines 485-560)

- `upsert_agent_run`: first call inserts; second call with a fresh random id for the same (target_id, role) updates the existing row, and the count stays at 1. Tier: SQLite is fine for logic.
- `upsert_agent_run` with role=single_agent when a second row would violate the partial unique index. Tier: needs real Postgres. The index is created by raw Postgres SQL at lines 183-190, which SQLite cannot reproduce.
- Partial index scope: two rows for the same target with role='pentesting' are allowed; two with role='single_agent' are rejected. Tier: needs real Postgres.
- `upsert_agent_run` with multiple pre-existing rows for (target, role): `.first()` has no ORDER BY, so which row gets overwritten is undefined. Test should ensure this is unreachable or pin a deterministic choice. Tier: SQLite is fine.
- `save_agent_run` (merge-by-id) keeps two concurrent pentesting sub-runs with the same (target, role) as distinct rows (the docstring is explicit about this). Tier: SQLite is fine.
- `save_agent_run` with an unknown id inserts a row with that id (merge-as-upsert). Pin the behavior. Tier: SQLite is fine.
- `get_agent_run` defaults role to single_agent, returns the most recent by recorded_at when several exist, and returns None for a missing role. Tier: SQLite is fine.
- `get_agent_runs_for_target` returns all roles, includes parent_run_id children, and spans sessions. Excludes other targets. Tier: SQLite is fine.

## Attack vectors (lines 563-618)

- `get_attack_vectors_for_target` scoping: a target with two sessions returns only the latest session's vectors, ordered by created_at. Tier: SQLite is fine.
- No session for the target: returns every vector for that target (fallback at lines 602-607). Tier: SQLite is fine.
- **Suspected defect.** Pre-migration vectors with session_id NULL disappear silently once the target has any session, because `session_id = X` is false for NULL. Test with a NULL-session vector present alongside a latest session. Decide whether this is intended. Tier: SQLite is fine (NULL semantics match).
- Explicit `session_id` short-circuits the lookup. Patch `get_latest_session_for_target` and assert it is not called. Tier: mocked dependency.
- `update_attack_vector` sets updated_at to a tz-aware now and mutates the caller's object. Tier: SQLite caveat. SQLite drops tzinfo on DateTime(timezone=True), so the aware-timestamp assertion is only meaningful on real Postgres (TIMESTAMPTZ).
- Lost update: a stale object passed to `update_attack_vector` overwrites a status change another writer committed in between. Tier: needs real Postgres with two connections for real isolation.

## attack_vectors_all_checked (lines 620-663)

- Zero vectors in the scoped session returns False. This is explicitly required by the docstring, so the test is not tautological. Tier: SQLite is fine.
- Parametrize over every AttackVectorStatus member: terminal statuses return True, PENDING or TESTING returns False. Enumerating the enum keeps new values covered automatically. Tier: SQLite is fine for logic. Native enum vs VARCHAR differs, but the in_() semantics match.
- Scoping: an older session with all terminal vectors plus a current session with one PENDING returns False. Tier: SQLite is fine.
- **Suspected defect.** When session_id is passed, line 645 replaces the scope list entirely (`scope = [AttackVector.session_id == current_test_session_id]`), dropping the `target_id` filter. `get_attack_vectors_for_target` keeps both filters. Test: passing a session_id that belongs to a different target should not affect this target's result. Expect this to fail today. Tier: SQLite is fine.

## Test sessions (lines 666-826)

- `add_test_session`, `get_test_session` (missing returns None), and `update_test_session` round-trip. Tier: SQLite is fine.
- `get_test_sessions_for_project`: project, target, and outcome filters combine. Results are ordered started_at desc, and other projects are excluded. Tier: SQLite is fine.
- `get_latest_session_for_target` returns the newest by started_at regardless of outcome: a newer ABORTED session beats an older RUNNING one. Tier: SQLite is fine. Avoid tied started_at, which is nondeterministic.
- `get_attack_vectors_for_session` returns only that session's vectors, ordered by created_at. Tier: SQLite is fine.
- `get_run_options_for_session` returns distinct (agent_run_id, role) pairs from AgentLog for that session only. Excludes NULL agent_run_id rows. Includes single_agent logs whose agent_run_id == target_id even with no AgentRun row. Tier: SQLite is fine (DISTINCT behaves the same).
- `get_agent_logs_for_session` filters: role, agent_run_id, log_type, and q (case-insensitive across content and tool_name), each alone and combined. total reflects filters before pagination. Tier: SQLite is fine for logic. ILIKE is native on Postgres and emulated on SQLite, so non-ASCII case-insensitivity needs real Postgres.
- Empty q (falsy) applies no filter. Tier: SQLite is fine.
- q containing `%` or `_`: these act as LIKE wildcards, so q="%" matches everything. Pin desired behavior (escape or document). Tier: SQLite is fine (LIKE wildcards match).
- Pagination: offset/limit windows, total independent of the page, offset past total returns an empty page with the correct total, limit=0. Tier: SQLite is fine.
- `from_end=True`: effective_offset = max(0, total - limit). With total < limit the offset is 0, and with total = 0 the page is empty. Tier: SQLite is fine.
- Negative offset or limit passed directly: Postgres raises ("OFFSET must not be negative" / "LIMIT must not be negative"), while SQLite treats LIMIT -1 as unlimited. Decide whether the method validates. Tier: needs real Postgres.
- **Paging stability.** `order_by(created_at)` has no tiebreaker. With many logs sharing a created_at across a page boundary, rows can duplicate or disappear across pages. Tier: needs real Postgres. SQLite usually returns insertion order, so the test would pass falsely there.

## delete_test_session (lines 828-841)

- Removes the session's AttackVector, AgentLog, AgentRun rows and the TestSession row, and leaves Vulnerability rows untouched (per the docstring). Tier: needs real Postgres for FK ordering, with the same SQLite caveat as delete_project.
- Vectors with assigned_run_id pointing at a same-session sub-run must be removed before the AgentRun (ordering). Tier: needs real Postgres.
- Reused root run: a single_agent root AgentRun whose session_id has moved to a newer session must survive deleting the older session. Tier: SQLite is fine.
- Deleting the newest session that currently owns a reused root run. Older sessions' AgentLog rows still carry that run's agent_run_id. Test that the older session is still readable through get_agent_logs_for_session and get_run_options_for_session. Whether this raises an FK error depends on whether AgentLog.agent_run_id has a real FK. Tier: needs real Postgres.
- Nonexistent session id: no error. Tier: SQLite is fine.
- Open question: there is no guard against deleting a RUNNING or PAUSED session in this method. Confirm the router enforces it (that code is outside this file).

## mark_orphaned_sessions_aborted (lines 843-897)

- A RUNNING session with no logs and no runs: outcome becomes ABORTED, ended_at = started_at, active_seconds unchanged. Tier: SQLite caveat on tz (see update_attack_vector).
- With logs: ended_at equals the max AgentLog.created_at for that session only. Other sessions' logs are ignored. Tier: SQLite is fine for logic.
- last_resumed_at set and no log after the resume: active_seconds increases by (last_activity - last_resumed_at), and last_resumed_at is cleared. Tier: SQLite caveat (tz).
- Resumed session with a log written before the resume: ended_at is last_resumed_at, not the stale log timestamp, so ended_at >= last_resumed_at. The comment at lines 873-878 calls this out. Tier: SQLite is fine for logic.
- PAUSED sessions are untouched (outcome, ended_at, last_resumed_at, active_seconds). Tier: SQLite is fine.
- ENDED and ABORTED sessions are untouched, and a second call is a no-op. Tier: SQLite is fine.
- Timezone mixing: candidates mix AgentLog.created_at, AgentRun.recorded_at, and last_resumed_at. On Postgres TIMESTAMPTZ these come back aware. On SQLite they come back naive, so the mixing bug (TypeError in max() or subtraction) would be missed. Tier: needs real Postgres.
- active_seconds never goes negative (max(0, ...) guard). Tier: pure unit once the helper is extracted.
- Open question: AgentRun rows left RUNNING for an aborted session are not updated here. Confirm this is intended and pin it with a test.

## Testability blockers

Importing this module has side effects and opens a live database connection and runs DDL. Order of events, top to bottom:

1. Lines 1-23 import SQLModel, SQLAlchemy, `from . import settings`, and the schema modules. The `settings` module's own import-time behavior was not reviewed.
2. Lines 28-255 define the class. No I/O happens at class definition.
3. Line 900 executes `db_manager = DatabaseManager(settings.database_url)` at import time.
4. `__init__`, line 30: `create_engine(db_url, echo=True)`. This is lazy and opens no socket yet.
5. `__init__`, line 32: `self.init_db()` runs immediately. The first real I/O is line 35, `self.engine.connect()`, before any test or app code can intercept.
6. `init_db`, lines 36-37: `CREATE EXTENSION IF NOT EXISTS vector` and commit. This needs privilege to create the extension.
7. Line 39: `SQLModel.metadata.create_all`, which runs DDL for every table.
8. Lines 48-138: one connection runs many ALTERs. Line 125 drops a column, and line 137 `SET NOT NULL` can raise and roll back the whole block. Any stale data therefore makes the import itself fail.
9. Lines 151-152: a separate AUTOCOMMIT connection runs `ALTER TYPE ... ADD VALUE`.
10. Lines 166-191: an inspector reflects the live DB, then the conditional agentrun migration runs.
11. Lines 196-255: further ALTERs and CREATE INDEX statements.

Consequences:
- Every module that imports `db_manager` (every router and service, presumably) needs a reachable Postgres with pgvector and the right privileges just to import. Pure-unit tests cannot avoid this.
- Constructing `DatabaseManager` in a test always runs init_db. There is no lazy path. The workaround of `DatabaseManager.__new__(DatabaseManager)` to test helpers like `_parse_uuid` is a hack, and it leaves `self.engine` unset for anything else.
- There is no injection point for the engine. The URL comes from `settings` at import time, and there is no way to pass a SQLite or test engine.
- Line 30 hardcodes `echo=True`, so every construction prints SQL. This is noise, not a blocker.
- There is no `dispose()` or close method, so engines and pooled connections created in tests are never released.

Recommended fix (already captured as §1.0 in the main plan): stop constructing and initializing at import. Either keep `db_manager` lazy (e.g., a `get_db_manager()` factory or a `None` placeholder populated at startup), or move `init_db()` out of `__init__` and into main.py's lifespan. Also accept an engine argument so tests can inject one, and add `dispose()`.
