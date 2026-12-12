# Implementation plan — Milestone 3: Remote Ollama connection

Spec: [docs/features/remote-ollama-connection.md](../features/remote-ollama-connection.md).
This plan breaks that spec into subtasks per CLAUDE.md rule 1, each with its
test (rule 2) and difficulty/model assignment (rule 6). Per rule 1 this plan
needs user acceptance before any implementation subtask starts.

## Scope note — four design decisions this plan adds beyond the spec's literal text

The spec describes *what* changes; these points are judgment calls made
while turning that into subtasks (the first two from the original planning
pass, the last two added after user feedback on this draft), flagged per
rule 1.3 rather than silently decided:

1. **`config.py`'s `ollama_url` stays env-only; `OllamaManager` becomes the
   single resolved-connection source of truth**, not `config.py` as the
   spec's "Backend / API" bullet list literally suggests. Making `Settings`
   (a `pydantic_settings.BaseSettings`, read once from `.env`) reach into the
   database for a value that changes at runtime would make a supposedly pure
   env-config object secretly stateful and DB-dependent, and risks a circular
   import (`database_manager.py` already imports `config.py`). Instead
   `OllamaManager` gains `base_url`/`headers` attributes (seeded from
   `settings.ollama_url` with no headers — today's behavior, byte-for-byte)
   and a `reconfigure(base_url, headers=None, timeout=None)` method that
   rebuilds its client and updates them. `Agent.__init__`/`changeModel` read
   `ollama_manager.base_url`/`.headers` instead of `settings.ollama_url`
   directly. This still satisfies every acceptance criterion in the spec —
   it only changes which module owns the resolved value.
2. **`PUT /ollama/connection`'s API-key semantics**: `GET` never returns the
   key (spec says so explicitly), so the Connection tab can't round-trip it
   through a normal "load, edit, save" cycle the way `UserOptions.vue` does
   for every other setting. `remote_api_key` in the `PUT` body is `None`/
   omitted → leave the existing encrypted key untouched; `""` (explicitly
   cleared by the user) → wipe it; non-empty → replace it. The dashboard
   field starts blank with a "leave blank to keep current key" placeholder
   when a remote connection with a key already exists, and only sends a
   value when the user actually typed into it. Without this, switching only
   the URL would silently delete a working key, and there is no spec text
   covering this case at all.
3. **Switching Local ↔ Remote must be cheap once both are configured once** —
   explicitly requested: the user wants to flip between an already-set-up
   Local and an already-set-up Remote connection without re-typing or
   re-testing either one every time. `remote_url`/`remote_api_key_encrypted`
   on the singleton row are **never cleared by switching `mode` away from
   "remote"** — only an explicit edit to those fields (per point 2 above)
   changes them. Since the Connection tab's Remote-only fields are hidden
   (`v-if`) whenever the Local radio is selected, there's no way to touch
   them while on Local anyway, so this is safe by construction, not just by
   convention. Concretely: once Remote has been saved at least once,
   switching Local→Remote→Local→Remote again is radio-click + Save each
   time, never a re-typed URL/key and never a required re-run of Test
   Connection (that button stays a pure convenience check, not a gate on
   Save — unchanged from the original draft).
4. **Current connection becomes shared, store-level state**, not private to
   the Connection tab — `AISettings.vue` (used both standalone in Settings
   and inside `ModelPickerDialog.vue`) needs to know which connection the
   model list it's displaying came from, per the user's feedback below.
   Per rule 4 ("one source of truth per concept... read everywhere"), the
   resolved connection is added to `momos_store.ts` as `ollama_connection:
   OllamaConnectionPublic | null` with `setOllamaConnection`/
   `loadOllamaConnection()`, mirroring `user_settings`'s existing shape in
   the same store exactly (see `loadUserSettings`/`setUserSettings`) rather
   than inventing a second, parallel pattern for what is structurally the
   same kind of value.
5. **`APP_ENCRYPTION_KEY` is provisioned by the backend itself, never by the
   user editing a file** — explicitly requested: switching to Remote
   through the Connection tab must work standalone, with no `.env` edit as
   a precondition. The spec's own suggested default ("generated once,
   added to `.env`... at implementation time") assumed a developer/operator
   doing that by hand; this plan replaces it with the backend generating
   and persisting the key itself, the first time it boots without one
   already set, into `backend/.env` — bind-mounted into the
   `momos-backend` container as `./backend:/app` (`docker-compose.yml`),
   so a write from inside the container *is* a write to the file on the
   host, durable across restarts, and it is the one file `config.py`'s
   `env_file=".env"` fallback actually reads today, since
   `docker-compose.yml`'s `environment:` block deliberately never sets
   `APP_ENCRYPTION_KEY` as a real container env var (unlike
   `POSTGRES_*`/`OLLAMA_*`, which always arrive as real env vars from the
   *root* `.env` via compose substitution, making their own `env_file`
   fallback dead code by comparison). The root `.env`/`.env.example`
   (README's documented, user-facing config surface) stays untouched by
   this feature entirely — `APP_ENCRYPTION_KEY` is backend plumbing, not a
   deployment choice the user is meant to make, so it deliberately isn't
   added there. An operator who *wants* to manage it themselves (their own
   secrets pipeline, injected as a real container env var) is never
   overridden — provisioning only fires when `settings.APP_ENCRYPTION_KEY`
   actually resolves empty.

## Assumptions carried over from the spec

- **No Alembic, no `ALTER TABLE`** — `OllamaConnectionSettings` is a brand
  new table, not a column added to an existing one, so `SQLModel.metadata.
  create_all()` in `database_manager.py`'s `init_db()` already picks it up
  with zero migration code — same reasoning Milestone 2's plan used for
  `AttackVector.extra_tool_groups` (a column, needing one `ALTER TABLE ...
  ADD COLUMN IF NOT EXISTS`), one level simpler here since this is a new
  table, not a new column.
- **Encryption lives in its own module** (`src/core/encryption_service.py`),
  not inlined into `connection_service.py` — the release plan already notes
  Milestone 4's `Foothold.password_encrypted` reuses "this same key/service,"
  so it needs to exist as its own importable thing now, not be extracted
  later under time pressure.
- **`APP_ENCRYPTION_KEY` is `Optional[str] = None` in `config.py`'s
  `Settings`**, not a required field — `Settings()` is constructed before
  the self-provisioning step (below) ever runs, so it must tolerate being
  momentarily unset at import time. In practice every deployment ends up
  with one moments after boot, Local or Remote, via `lifespan`'s call to
  `encryption_service.ensure_encryption_key_provisioned()` (Scope note
  point 5) — this subsumes the spec's "fails fast at startup" requirement
  in the normal case (the key is provisioned before any Remote save could
  ever hit a missing-key path) while keeping the explicit runtime check in
  `connection_service.py`'s save path as a defensive backstop, not the
  primary mechanism.
- **Switch-guard concurrency**: the spec's "N agent(s) currently running"
  check needs to be atomic with the save itself — a slot acquired in the gap
  between "check passed" and "write committed" would reproduce exactly the
  half-finished-run scenario the whole guard exists to prevent (see the
  spec's own "Decisions" section). `run_registry.py` already serializes
  `acquire_agent_slot`/`release_agent_slot` under one `asyncio.Condition`
  (`_project_slot_condition`); this plan adds one more function
  (`run_exclusively_if_idle`) that takes that same lock, checks the existing
  `_global_slot_count` is `0`, and only then runs the save+reconfigure as one
  unit while still holding it — rather than a plain "check, then separately
  write" that leaves that gap open.
- **Dry-run timeout**: `POST /ollama/connection/test` uses a fixed 15s
  client timeout (long enough to not false-positive a slightly slow remote
  host, short enough that the Test Connection button doesn't hang
  indefinitely against a dead one). Separately, the spec's own open question
  — the *saved* Remote connection's call timeout used for real agent runs —
  is set to 120s, per the spec's own suggested default; both are easy to
  retune later via one constant each, not a design dependency.

## Subtasks

### Part E — Encryption service (foundational, do first)

**E1 — `cryptography` dependency + `APP_ENCRYPTION_KEY` + `encryption_service.py`**
- **Changes**: Add `cryptography` to `backend/pyproject.toml`'s dependencies
  (confirmed not currently installed). `config.py`'s `Settings` gains
  `APP_ENCRYPTION_KEY: Optional[str] = None`. New
  `backend/src/core/encryption_service.py`:
  - `encryption_key_configured() -> bool` — `bool(settings.APP_ENCRYPTION_KEY)`.
  - `encrypt_secret(plaintext: str) -> bytes` — raises a new
    `EncryptionKeyMissingException` (added to `utils/exceptions.py`,
    matching that file's existing one-liner exception style) if
    `APP_ENCRYPTION_KEY` isn't set, rather than ever writing plaintext.
  - `decrypt_secret(ciphertext: bytes) -> str` — same missing-key guard.
  - Both build a `cryptography.fernet.Fernet` from
    `settings.APP_ENCRYPTION_KEY.encode()` per call (cheap, stateless — no
    benefit to caching a `Fernet` instance here).
  - `ensure_encryption_key_provisioned() -> None` — the zero-touch piece
    from Scope note point 5. If `settings.APP_ENCRYPTION_KEY` is already
    set (whether from a real env var or an existing `.env` line), does
    nothing. Otherwise: generates one (`Fernet.generate_key().decode()`),
    resolves the configured env file path off `Settings.model_config[
    "env_file"]` (not a hardcoded `"backend/.env"` literal, so this tracks
    `config.py` if that's ever changed) relative to the current working
    directory, reads its current text if the file exists (empty string if
    not), and — only if no uncommented `APP_ENCRYPTION_KEY=` line is
    already present in that text (an operator-managed key some other way
    must never be silently overwritten) — appends `f"APP_ENCRYPTION_KEY=
    {key}\n"` and writes the file back. Raises on any write failure
    (permissions, read-only filesystem) rather than swallowing it and
    continuing with an in-memory-only key that a restart would lose,
    silently breaking decryption of anything already encrypted under it.
    Finally sets `settings.APP_ENCRYPTION_KEY = key` on the live
    `Settings` singleton so the *current* process can use it immediately,
    without waiting for a restart to re-read the file it just wrote.
- **Test**: `tests/unit/core/test_encryption_service.py` — round-trip
  encrypt→decrypt returns the original string; `encrypt_secret`/
  `decrypt_secret` each raise `EncryptionKeyMissingException` when
  `settings.APP_ENCRYPTION_KEY` is `None` (monkeypatched); two different
  calls to `encrypt_secret` with the same plaintext produce different
  ciphertext (Fernet includes a random nonce/IV — asserts this isn't
  accidentally using a deterministic mode, which would leak whether two
  stored keys are identical). `ensure_encryption_key_provisioned`, against
  a temp file standing in for the env file (monkeypatch the resolved
  path — never touch the real `backend/.env` from a test): with no key set
  and no file, creates the file with one `APP_ENCRYPTION_KEY=` line and
  updates the live `settings` object; run twice in a row, the second call
  is a no-op and the file gains no second line (the idempotency this
  whole mechanism depends on for "never silently re-key and brick existing
  ciphertext"); with a pre-existing `APP_ENCRYPTION_KEY=<value>` line
  already in the file (operator-managed) but `settings.APP_ENCRYPTION_KEY`
  unset for some reason, does **not** overwrite that line — verify by
  asserting the file's bytes are unchanged, not just that it still
  contains *a* key.
- **Difficulty / model**: Hard — Sonnet. Small amount of code, but it's a
  security primitive reused by Milestone 4, and the provisioning function
  is the one piece in this whole milestone that durably mutates a file
  outside the database — worth one careful pass over both "did I just
  invent my own crypto" and "can this ever double-write or silently drop
  an operator's own key" rather than a template copy.

### Part O — Connection settings backend

**O1 — `OllamaConnectionSettings` schema + `database_manager.py` CRUD**
(depends on nothing — can start immediately, in parallel with E1)
- **Changes**: New `backend/src/schemas/ollama_connection_scheme.py`,
  mirroring `user_settings_scheme.py`'s singleton-row shape exactly:
  - `OllamaConnectionSettingsBase(SQLModel)`: `mode: str = "local"`,
    `remote_url: str = ""`, `remote_api_key_encrypted: Optional[bytes] =
    Field(default=None, sa_column=Column(LargeBinary))`.
  - `OllamaConnectionSettings(OllamaConnectionSettingsBase, table=True)`:
    `id: int = Field(default=1, primary_key=True)` — singleton, same
    reasoning as `UserSettings.id`.
  - `ollama_connection_settings_factory() -> OllamaConnectionSettings` —
    seeds `mode="local"`, `remote_url=""`, `remote_api_key_encrypted=None`
    (existing deployments stay on Local with no row needed to behave
    exactly as today, per the spec's first acceptance criterion).
  - `database_manager.py` gains `get_ollama_connection_settings(create_new:
    bool = True)` and `update_ollama_connection_settings(settings)`, copied
    from `get_user_settings`/`update_user_settings` line for line (lazy
    create on first read, `session.merge` on update).
- **Test**: `tests/unit/schemas/test_ollama_connection_scheme.py` (mirrors
  `test_user_settings_scheme.py`) — factory defaults to `mode="local"`,
  `remote_url=""`, `remote_api_key_encrypted=None`. `tests/integration/
  test_database_manager.py` (real Postgres via the existing `pg_container`
  fixture — reuses infra already in the suite, not a new Docker dependency)
  — three cases mirroring that file's own `test_get_user_settings_*`/
  `test_update_user_settings_*` tests: singleton row created on first read,
  never creates a second row across repeated reads, and an update (including
  a non-trivial `remote_api_key_encrypted` byte string) persists and reads
  back byte-for-byte through Postgres's `BYTEA` column.
- **Difficulty / model**: Easy — Haiku. Exact copy of an existing pattern,
  down to the test shapes.

**O2 — `connection_service.py` + atomic switch guard**
(depends on E1 + O1)
- **Changes**:
  - `run_registry.py` gains `run_exclusively_if_idle(action: Callable[[],
    Awaitable[T]]) -> T` — acquires `_project_slot_condition`, raises a new
    `ConnectionSwitchBlockedException(message, running_count)` (added to
    `utils/exceptions.py`, same shape as `SessionIsRunningException`) if
    `_global_slot_count > 0`, otherwise awaits `action()` while still
    holding the lock, so no `acquire_agent_slot` call can interleave between
    the check and the save+reconfigure.
  - New `backend/src/services/connection_service.py`, static-method class
    like `OllamaService`/`UserSettingsService`:
    - `get_connection() -> OllamaConnectionPublic` — `mode`, `remote_url`,
      and `has_remote_api_key: bool` (`remote_api_key_encrypted is not
      None`), never the key itself. `remote_url`/`has_remote_api_key` are
      always read off the row regardless of the row's current `mode` (per
      Scope note point 3) — this is what lets the Connection tab prefill
      Remote's fields even while Local is currently selected, so switching
      back doesn't start from a blank form.
    - `save_connection(update: OllamaConnectionUpdate) ->
      OllamaConnectionPublic` — validates `mode == "remote"` implies
      non-empty `remote_url` (else `ValueError`, mapped to 400 by the
      router); if `remote_api_key` is non-empty, calls
      `encryption_service.encrypt_secret` (propagating
      `EncryptionKeyMissingException` if `APP_ENCRYPTION_KEY` isn't set —
      the save-time half of the spec's fail-fast requirement); applies the
      `None`/`""`/non-empty key semantics from the Scope note above.
      Switching `mode` alone (URL/key omitted/unchanged in the request)
      never touches `remote_url`/`remote_api_key_encrypted` — a bare mode
      flip is just `UPDATE ... SET mode = ...`, so flipping back later
      reads the exact same URL/key it had before (Scope note point 3).
      Wraps the DB write (`db_manager.update_ollama_connection_settings`)
      *and* `ollama_manager.reconfigure(...)` in one
      `run_exclusively_if_idle` call so both happen atomically with the
      running-agent check. `reconfigure` is called on **both** outcomes,
      not just a save that lands on Remote — saving Local must actively
      repoint the live `ollama_manager` back to `settings.ollama_url`
      too, or flipping Remote→Local would leave it silently still
      pointed at the old Remote endpoint until the next restart. The
      Local branch passes **no** `timeout` override (not
      `SAVED_CONNECTION_TIMEOUT_SECONDS`) — only a saved Remote
      connection gets the longer timeout; Local must stay on
      `AsyncClient`'s own default, per "Local mode is exactly today's
      behavior" in the spec's Behavior details, matching O4's boot path
      below, which also leaves a fresh/Local row untouched.
    - `test_connection(url: str, api_key: Optional[str]) ->
      OllamaConnectionTestResult` — builds a throwaway `ollama.AsyncClient
      (url, headers=..., timeout=15.0)` (never touches the saved
      singleton), calls `.list()`, measures wall-clock latency. **The
      exception types here were verified against the actual installed
      `ollama` package (`.venv/lib/.../ollama/_client.py`), not assumed —
      `AsyncClient._request_raw` already catches `httpx.HTTPStatusError`
      and `httpx.ConnectError` itself and re-raises them as its own types,
      so catching the raw `httpx` exceptions for those two cases would
      silently never match:**
      - A refused connection or DNS failure surfaces from `ollama` as a
        plain builtin **`ConnectionError`** (`_request_raw`'s own
        `except httpx.ConnectError: raise ConnectionError(...)`) → `error=
        "connection refused or host unreachable"`.
      - A non-2xx response surfaces as **`ollama.ResponseError`** (has
        `.status_code`) → check `e.status_code in (401, 403)` → `error=
        "authentication failed"`; any other status → `error=str(e)`.
      - `httpx.ConnectTimeout`/`httpx.ReadTimeout` are genuinely **not**
        caught anywhere inside `ollama`'s client (confirmed by reading
        `_request_raw`), so these two propagate raw and must be caught
        directly → `error="timed out — endpoint may be cold/waking up"`
        (the spec's "sleeping HF Space" edge case, called out by name so
        the user can tell it apart from a wrong URL).
      - Anything else → the exception's own message.
  - New Pydantic schemas in `ollama_connection_scheme.py`:
    `OllamaConnectionPublic(mode, remote_url, has_remote_api_key: bool)`,
    `OllamaConnectionUpdate(mode, remote_url, remote_api_key: Optional[str]
    = None)`, `OllamaConnectionTestRequest(remote_url, remote_api_key:
    Optional[str])`, `OllamaConnectionTestResult(reachable: bool,
    latency_ms: Optional[float], error: Optional[str])`.
- **Test**: `tests/unit/services/test_connection_service.py` — table-driven
  per CLAUDE.md 2.1 (this is the security/availability-critical piece this
  milestone exists for):
  - `save_connection` with any agent slot held (fake `run_registry` with
    `_global_slot_count` patched `>0`) raises `ConnectionSwitchBlockedException`
    and neither the DB row nor `ollama_manager`'s live client changed.
    Verify by temporarily removing the `run_exclusively_if_idle` wrapping
    and confirming this test goes red.
  - `save_connection(mode="remote", remote_url="")` raises `ValueError`
    before touching the DB.
  - `save_connection` with a key but `APP_ENCRYPTION_KEY` unset raises
    `EncryptionKeyMissingException`, DB untouched.
  - `save_connection(remote_api_key=None)` on an existing remote row with a
    key leaves `remote_api_key_encrypted` unchanged; `remote_api_key=""`
    clears it; a non-empty value replaces it (encrypted, not plaintext —
    assert the stored bytes never equal the plaintext key).
  - Save Remote with a URL+key, then save Local (mode only) — `remote_url`/
    `remote_api_key_encrypted` are still the Remote values afterward; a
    subsequent save back to Remote with no URL/key in the request restores
    that exact same connection. `get_connection()`'s `has_remote_api_key`
    reflects the stored key regardless of which mode is currently active.
    This is the one test directly protecting the "switch without
    re-entering anything" requirement — verify by making a bare mode switch
    also clear `remote_url` and confirming this test goes red.
  - `test_connection` against a mocked client whose `.list()` raises, in
    turn, a builtin `ConnectionError`, `httpx.ConnectTimeout`,
    `ollama.ResponseError("unauthorized", status_code=401)`, and a generic
    `Exception` — returns the four distinct `error` strings above, not a
    shared generic one — verify by collapsing the mapping to one branch
    and confirming this test goes red.
  - `get_connection` never includes the key in its return type at all (a
    type-level check: `OllamaConnectionPublic` has no `remote_api_key*`
    field), not just "doesn't populate it."
- **Difficulty / model**: Hardest — Sonnet, high effort. The atomic
  switch-guard is the actual mechanism the spec's "block switching while
  agents run" decision depends on, and the key semantics above are easy to
  get subtly wrong (e.g. accidentally overwriting a key on every URL-only
  edit) in a way that's expensive to notice later. Give the subagent the
  exact `None`/`""`/non-empty semantics and the `run_exclusively_if_idle`
  design verbatim, not just the goal.

**O3 — `connection_router.py`**
(depends on O2 — thin wiring once the service's exceptions are typed)
- **Changes**: New `backend/src/routers/connection_router.py`, same
  try/except-and-map-to-`HTTPException` shape as `user_settings_router.py`/
  `ollama_router.py`:
  - `GET /ollama/connection` → `ConnectionService.get_connection()`.
  - `PUT /ollama/connection` → `ConnectionService.save_connection(data)`;
    catches `ConnectionSwitchBlockedException` → 409 with its message,
    `ValueError` → 400, `EncryptionKeyMissingException` → 500 with a message
    naming `APP_ENCRYPTION_KEY` specifically (an operator-actionable error,
    not a generic "internal error").
  - `POST /ollama/connection/test` → `ConnectionService.test_connection(...)`
    — always `200` with the typed `reachable`/`error` result, even when
    `reachable=False` (that's a normal outcome of a dry run, not a server
    error).
  - Registered in `src/routers/__init__.py` and `main.py` (`app.
    include_router(connection_router, prefix="/api")`), alongside the
    existing `ollama_router`/`user_settings_router` lines.
- **Test**: `tests/unit/routers/test_connection_router.py`, mirroring
  `test_user_settings_router.py`'s FastAPI `TestClient`-against-a-mocked-
  service style — one case per status code above (200/400/409/500), plus a
  round-trip GET→PUT→GET showing the PUT's effect through the public shape.
- **Difficulty / model**: Easy — Haiku. Copies `user_settings_router.py`'s
  exact structure; every status-code decision was already made in O2.

**O4 — `OllamaManager.reconfigure` + startup wiring**
(depends on O1 + E1's `ensure_encryption_key_provisioned`; independent of
O2/O3 — different files)
- **Changes**: `ollama_manager.py`'s `OllamaManager.__init__` keeps
  constructing `self.client = AsyncClient(settings.ollama_url)` exactly as
  today (so every existing test/call site that builds one directly, with no
  DB involved, is unaffected) but now also sets `self.base_url =
  settings.ollama_url` and `self.headers: dict[str, str] = {}`. New method
  `reconfigure(self, base_url: str, headers: Optional[dict] = None,
  timeout: Optional[float] = None) -> None` rebuilds `self.client =
  AsyncClient(base_url, headers=headers or {}, **({"timeout": timeout} if
  timeout else {}))` and updates `self.base_url`/`self.headers`.
  `main.py`'s `lifespan`, right after `db_manager.init_db()` (which seeds
  the singleton row on a fresh DB), adds the zero-touch provisioning step
  (Scope note point 5) and the "apply a saved Remote connection on boot"
  behavior:
  ```python
  encryption_service.ensure_encryption_key_provisioned()  # always — Local or Remote

  connection = db_manager.get_ollama_connection_settings()
  if connection.mode == "remote":
      # Defensive only — ensure_encryption_key_provisioned() above means
      # this should be unreachable in practice; kept as the literal
      # fail-fast backstop the spec calls for, in case provisioning itself
      # was ever bypassed (e.g. a future code path that skips lifespan).
      if not encryption_service.encryption_key_configured():
          raise RuntimeError(
              "A remote Ollama connection is configured but APP_ENCRYPTION_KEY "
              "is not set — refusing to start rather than risk storing the "
              "API key unencrypted."
          )
      key = (
          encryption_service.decrypt_secret(connection.remote_api_key_encrypted)
          if connection.remote_api_key_encrypted else None
      )
      headers = {"Authorization": f"Bearer {key}"} if key else None
      ollama_manager.reconfigure(connection.remote_url, headers=headers, timeout=120.0)
  ```
  The practical effect: a brand-new install never has to touch any `.env`
  file at all, for either mode — the key exists by the end of this one
  startup step, and Remote can be turned on entirely from the Connection
  tab (F2) from that point on.
  A fresh/Local row takes neither branch, leaving `ollama_manager` on its
  constructor default — satisfies "behaves exactly as today" with zero
  extra calls.
- **Test**: `tests/unit/core/test_ollama_manager.py` — `reconfigure` updates
  `base_url`/`headers` and the next `list_models()` call goes through the
  new client (assert against `fake_ollama_client`'s recorded `host`/
  `headers`, same fixture style this file already uses). `tests/unit/
  test_main.py` (new, or wherever `lifespan` is already covered if
  anywhere) — a Remote row with `APP_ENCRYPTION_KEY` unset raises before
  `yield` (startup aborts); a Remote row with the key set calls
  `ollama_manager.reconfigure` with the decrypted header; a Local/absent row
  calls `reconfigure` zero times.
- **Difficulty / model**: Hard — Sonnet. Not complex code, but it's the
  literal fail-fast gate the spec calls out by name — worth a deliberate
  pass over the exact ordering (decrypt-before-reconfigure, never log the
  decrypted key) rather than a quick copy.

**O5 — `Agent`/`changeModel` wiring**
(depends on O4 — needs `ollama_manager.base_url`/`.headers` to exist;
independent of O1–O3, different files)
- **Changes**: `agent.py:331`'s `self.ollama_url = settings.ollama_url`
  becomes reading `ollama_manager.base_url` (stored as `self.ollama_url` for
  the rest of the class to keep using unchanged) plus a new
  `self.ollama_headers = ollama_manager.headers`. `changeModel` (~line 1286)
  passes `client_kwargs={"headers": self.ollama_headers}` to `ChatOllama`
  only when `self.ollama_headers` is non-empty (confirmed via
  `langchain_ollama`'s `chat_models.py`: `client_kwargs` alone builds both
  the sync and async httpx clients, no need for `async_client_kwargs`
  separately) — omitting the kwarg entirely in the Local case keeps
  construction byte-for-byte identical to today.
- **Test**: extend whatever existing `Agent.changeModel`/`__init__` unit
  test already exists (`tests/unit/agent/test_agent.py` or similar) — a case
  asserting `ChatOllama` is constructed with no `client_kwargs` when
  `ollama_manager.headers == {}` (today's path, must stay unchanged) and
  with the bearer header when non-empty (mock `ollama_manager`, assert the
  `ChatOllama(...)` call's kwargs directly — this is the one property that
  actually gets the API key onto outgoing requests, worth asserting
  directly rather than trusting it transitively).
- **Difficulty / model**: Hard — Sonnet. Small diff, but it's the one place
  the whole feature's actual payoff (the agent's LLM calls reaching the
  remote endpoint with auth) lands — a silently-dropped `client_kwargs`
  here would make everything upstream of it pointless while still looking
  done.

### Part F — Dashboard

**F1 — API client regeneration**
(depends on O3 landing on a running backend)
- **Changes**: Run `yarn api:sync` (`openapi-ts` against the local
  backend's `/openapi.json`) to regenerate `src/api/{client,sdk,types}.gen.ts`
  with the three new `connection_router.py` operations and their schemas.
  No hand-written code in this subtask — purely regenerating the existing
  generated client, same as any other backend-endpoint-adding milestone.
- **Test**: N/A — generated code; `yarn type-check` passing afterward is
  the check (a missing/renamed operation shows up as a type error in F2).
- **Difficulty / model**: Easy — Haiku. One command, verified by type-check.

**F2 — Connection tab (`ConnectionSettings.vue`)**
(depends on F1)
- **Changes**: New `dashboard/src/components/Settings/ConnectionSettings.vue`,
  structured like `UserOptions.vue`'s settings-card pattern but **explicit
  Save/Test buttons instead of autosave** (deliberate: autosaving a
  connection switch would fire `PUT /ollama/connection` — and therefore the
  409 guard — on every keystroke, which is both wasteful and would make the
  "agents running" error flash transiently while the user is mid-edit).
  - Local/Remote radio. URL text field and masked (`type="password"`) API
    key field, both `v-if` Remote-only. The key field starts empty with a
    placeholder reading "leave blank to keep current key" when the loaded
    connection is already Remote with a key set (per the Scope note above);
    a local `keyTouched` flag, set `true` on the field's first `input`
    event, decides whether `remote_api_key` is included in the `PUT` body
    at all (included as typed if touched, omitted if not).
  - "Test Connection" button calls `POST /ollama/connection/test` with the
    *currently typed* (unsaved) URL/key and renders a status line: "✓
    Reachable (123ms)" or "✗ <error>" from the response — client-side
    rejects an empty URL before even calling the API (per the spec's edge
    case), same pattern `ScopeRangeInput.vue`'s inline validation already
    uses elsewhere in this codebase.
  - On mount, loads via `store.loadOllamaConnection()` (new store action,
    below) instead of calling the API directly — `remote_url`/
    `has_remote_api_key` prefill the form even when `mode` comes back
    `"local"` (Scope note point 3), so the Remote fields already show the
    last-configured values the moment the user flips the radio, with
    nothing to re-type. The key field itself still always starts blank
    (never recoverable — it's never returned by `GET`); when
    `has_remote_api_key` is true it shows the "leave blank to keep current
    key" placeholder instead of a generic one.
  - "Save" button calls `PUT /ollama/connection`. On success, calls
    `store.setOllamaConnection(result.data)` (so every other component
    reading the shared state — F3's `AISettings.vue` fix — updates without
    a page reload) and `aiModelsManager.refreshInstalledModels()` so the
    singleton `installed_models` ref (`tools.ts`) reflects the new
    connection's model list immediately — this is what makes the Model
    Picker / mismatch warning (F4) correct right away too. On a 409
    response, shows that message inline instead of silently no-opping (per
    the spec's explicit requirement) and does **not** clear the form.
  - New `momos_store.ts` state: `ollama_connection: OllamaConnectionPublic |
    null`, `setOllamaConnection(connection)`, `async loadOllamaConnection()`
    — copied line-for-line from `user_settings`/`setUserSettings`/
    `loadUserSettings`'s existing shape (same file, ~line 472).
  - ~~New `SettingsDialog.vue` tab~~ **Amended after F5 visual review**: the
    user reviewed a standalone "Connection" tab and asked for it folded into
    the AI tab instead, so the connection switcher sits next to the models
    it controls rather than needing its own trip through Settings.
    `ConnectionSettings.vue` is unchanged as a component; only where it
    renders moves — from `SettingsDialog.vue` into `AISettings.vue`, above
    its search/pill toolbar. **Further amended after a second F5 round**:
    the user asked for it collapsible after seeing it always-expanded
    ("it should be collapsable") — collapsed by default, showing a
    one-line "Local"/"Remote (url)" summary in its header, expanding on
    click. The
    `USER_SETTINGS_KEYS.CONNECTION` tab entry and its `SettingsDialog.vue`
    wiring are removed entirely, and AISettings' own connection-context pill
    (originally specified below, in F3) is removed too — redundant once the
    full Local/Remote switcher is always on screen in the same view, and a
    second source of truth for "what connection is active" is exactly the
    kind of duplication CLAUDE.md rule 4 says not to keep.
  - New `settings.*` strings in `en.ts` for every label above.
- **Test**: `ConnectionSettings.spec.ts` (Vitest + `@vue/test-utils`,
  mocking the generated API client the way `UserOptions.spec.ts` already
  mocks `getUserSettings`/`updateUserSettings`):
  - Loads existing Local connection → Remote-only fields hidden, but a
    mocked `has_remote_api_key: true`/`remote_url` already set shows the
    "leave blank to keep current key" placeholder once Remote is selected,
    without the user typing anything first.
  - Switching to Remote reveals URL/key fields; Save with an empty URL
    never calls the API (client-side rejection).
  - Test Connection renders the reachable/unreachable text from a mocked
    response, including the distinct error string.
  - Save on a 409 response shows that message and leaves the form's values
    untouched (doesn't revert to the pre-edit state).
  - Editing only the URL (key field never touched) sends `remote_api_key:
    undefined`/omitted in the PUT body, not an empty string — the one test
    directly protecting the Scope note's key-preservation behavior; verify
    by breaking `keyTouched`'s gating and confirming this goes red.
  - A successful Save calls `store.setOllamaConnection` with the response —
    the one test protecting the new shared-state wiring other components
    (F3) depend on.
- **Difficulty / model**: Hard — Sonnet. New component with real state
  (three distinct save-affecting booleans: mode, keyTouched, pending test
  result) and two UI subtleties that are genuinely easy to get wrong
  silently: key preservation, and prefilling Remote fields from a Local-
  mode response.

**F3 — `AISettings.vue` redesign: filter sidebar + grid** (requested
directly, not in the written spec — flagged per rule 1.3/1.4 the same way
Milestone 2's Part R/S were; design chosen from
[a mockup comparing two directions](https://claude.ai/artifact/F3YghcaAuxoEW2GTnxDygH)
— the user picked "Proposal B" over a lower-risk incremental polish)
(depends on F2's store additions landing — `store.ollama_connection` — not
the rest of that component; otherwise independent of F2/F4, different files)
- **Why this is in scope**: the user flagged two things while reviewing
  this plan: (a) `AISettings.vue` was "never truly finished" — its search
  `<input>` (template line 5) has no `v-model` and no filtering logic at
  all today, a dead control, and every family group renders permanently
  expanded with no way to collapse one; and (b) once Milestone 3 lands,
  this same component (standalone in Settings, and reused inside
  `ModelPickerDialog.vue`) shows a model list that now depends on which
  connection is active, with nothing on screen saying which one. **`AIBox.vue`
  is explicitly out of scope** — the user specifically wants its
  hover-to-expand metadata behavior kept exactly as it is; this subtask
  touches `AISettings.vue` only, zero changes to `AIBox.vue`.
- **Design, chosen over the lower-risk alternative**: replace the
  always-stacked Installed/Recommended/by-family sections with a filter
  sidebar (reusing the same list-of-buttons pattern `SettingsDialog.vue`
  already uses for its own Settings tabs — one source of truth for "a
  vertical filter rail," not a second bespoke one) plus a single result
  grid, rather than keeping every section stacked and merely making them
  collapsible. The user picked this specifically because it reads cleaner
  and scales better once a Remote connection can expose a much larger — and
  differently-shaped — model catalogue than the curated local
  recommendations list. Sidebar entries, top to bottom: **All models**,
  **Installed**, **Recommended — Agent**, **Recommended — Parsing**, a
  divider, then one entry per family (alphabetical), each showing a live
  count. Selecting an entry filters the main grid to just that bucket; "All
  models" shows every model flat, with no family sub-headers inside the
  grid itself (family only matters for building the sidebar's own filter
  list, not for grouping within a result set).
- **Changes**:
  - A new computed, merged model list — **this is the one real design
    subtlety, worth spelling out exactly rather than leaving to
    implementation**: `aiModelsManager.downloadable_models` (the curated
    catalog, carries `recommended`/`family`) and `.installed_models` (every
    actually-installed model, `recommended` always `null`, but `family`
    still populated — `ollama_service.get_models_list()` reads it straight
    from Ollama's own `show()` response, not from the catalog) overlap for
    any model that's both recommended *and* installed. Merge by `name`,
    preferring the `downloadable_models` entry's metadata (it has the
    `recommended` tag the installed-only entry never does) and setting
    `installed: true` on it whenever that name also appears in
    `installed_models` — never two cards for the same model name, and
    never a recommended+installed model losing its `recommended` tag after
    the merge. This merged list (not either source alone) is what "All
    models"/family counts are computed from, so a model the user pulled
    manually (not in the curated catalog at all) still shows up under its
    real family instead of silently vanishing from every view except
    "Installed".
  - Wire the search input: `v-model="searchQuery"` (new `ref("")`),
    case-insensitive substring match against `model.name`, applied on top
    of whichever sidebar filter is currently active (both narrow the same
    merged list — matches the mockup's behavior exactly).
  - A "no models match" empty state (`$t("models.no_search_results")`) when
    the active filter + search combination yields zero results.
  - ~~A one-line connection-context pill next to the search box~~
    **Removed per the F5 amendment above**: `ConnectionSettings.vue` now
    renders directly inside this component (above the toolbar), so its own
    Local/Remote switcher already shows which connection is active —
    a separate read-only pill driven by a second read of
    `store.ollama_connection` would just be the same fact rendered twice.
  - Sidebar collapses to a horizontally-scrollable chip row below the
    `SettingsDialog`'s own existing narrow-width breakpoint, rather than
    disappearing or overlapping the grid.
- **Test**: `AISettings.spec.ts` (new, or extend if one exists):
  - A model present in both `downloadable_models` and `installed_models`
    renders exactly one card under "All models" and under its family
    filter, with `installed: true` **and** its `recommended` tag both
    intact — the one test directly protecting the merge-precedence rule
    above; verify by swapping the merge's precedence and confirming this
    goes red.
  - A model only in `installed_models` (not in the catalog at all) still
    appears under "All models" and under its own family's sidebar entry.
  - Selecting a sidebar entry filters the grid to that bucket only, and the
    sidebar's own counts match the merged list, not either source alone.
  - Typing a query narrows whichever filter is active; a query matching
    nothing in the active filter shows the empty-results message.
  - `ConnectionSettings` renders as a child of `AISettings` (smoke-level —
    its own save/test/key-preservation behavior stays covered by
    `ConnectionSettings.spec.ts`, not re-tested here per rule 4).
  - A snapshot-style assertion that `AIBox` still receives the exact same
    props (`model`/`installed`/`selected`) it does today, proving this
    subtask left its contract untouched.
- **Difficulty / model**: Hard — Sonnet. This is a bigger template
  restructure than a minimal fix would be (new sidebar, new filter state,
  a merged-list computed property), and the merge-precedence rule above is
  exactly the kind of thing that's silently wrong in a way a quick visual
  check wouldn't catch (a duplicated card, or a recommended model that
  quietly loses its tag once installed) — give the subagent the precedence
  rule verbatim, not just "merge the two lists."

**F4 — Model-mismatch warning**
(depends on F2 for `aiModelsManager.refreshInstalledModels()` being called
on switch; otherwise independent — different files)
- **Changes**: `ProjectSettingsPage.vue`'s six model-field `field-group`
  blocks (`base_model_name`, `parsing_model_name`, and the four role fields
  at lines ~138–288) each gain one conditional line below their button:
  `<span v-if="modelName && !aiModelsManager.isInstalled(modelName)"
  class="text-red">{{ $t('settings.model_not_available', { name:
  modelName }) }}</span>` — reuses `aiModelsManager.isInstalled` (`tools.ts`,
  already used by `ModelPickerDialog.vue` for the exact same check) and the
  existing `text-red` class already used for this file's other inline
  warnings (e.g. `loadError` in `UserOptions.vue`) — no new CSS. A small
  `modelNameFor(field)`-style helper or six inline computed checks, whichever
  reads more directly given the six near-identical blocks already in the
  file (not a new abstraction — see CLAUDE.md rule 4, a third occurrence is
  the trigger to extract, and this is the first time this exact check is
  needed here).
- **Test**: extend `ProjectSettingsPage.spec.ts` — a project settings object
  whose `base_model_name` isn't in a mocked `aiModelsManager.installed_models`
  renders the warning; a model that *is* installed renders nothing; an empty
  (`""`, "not chosen yet") model field never renders the warning regardless
  of installed state (per the project's existing "empty string = not chosen
  yet" convention, referenced directly in the spec's own "Relevant code").
- **Difficulty / model**: Hard — Sonnet. Six near-identical insertion points
  in a 1000+ line file — easy to apply correctly to five and miss the sixth;
  worth one careful full pass, not a mechanical find-replace a cheaper model
  might only half-apply.

**F5 — Visual review** (not delegated — done interactively once F2–F4 land,
per rule 5)
- First pass reviewed with `ConnectionSettings.vue` as its own "Connection"
  Settings tab; the user asked, via an artifact comment on that round, to
  fold it into the AI tab instead — see the amendment at F2's
  `SettingsDialog.vue` bullet and F3's connection-pill bullet above. A
  second screenshot pass after that change replaces the standalone-tab
  screenshots below with the merged-into-AI-tab layout.
- Screenshots: Connection controls (now inside the AI tab, above the
  toolbar) in Local mode (default), switched to Remote (empty), Remote with
  values + a successful Test Connection result, Remote with a failed Test
  Connection result (each distinct error string), Save blocked by the 409
  "agents running" message, and Remote re-selected after a prior Local
  session showing the preserved URL/"leave blank" key placeholder (Scope
  note point 3 — this is the screenshot that actually proves "easy
  switching" rather than just the code). `AISettings.vue`'s sidebar+grid
  layout below the connection controls: "All models" default view,
  "Installed" and a family entry selected, a search query active within a
  filter (matches, and zero matches), the sidebar collapsed to its
  narrow-width chip row, and the same component embedded inside
  `ModelPickerDialog.vue` (selection highlighting via `.is-selected` still
  working there — including its own embedded connection controls, now part
  of the same component). Project Settings page with one model-mismatch
  warning showing (long model name, to check for
  wrapping/overflow) and with none. Published as one Artifact per rule 5,
  each screenshot labelled with its state.

### Part T — The "temporary Docker Ollama" integration test

This is the piece the user specifically asked for: a **real**, ephemeral
Ollama server in Docker to exercise the actual reachable-connection path,
rather than only mocking `ollama.AsyncClient` for every case. Per CLAUDE.md
rule 2 ("pick the cheapest test that would actually fail"), this only covers
what a mock can't prove — that `connection_service.test_connection`/
`save_connection` + `OllamaManager.reconfigure` actually talk to a real
server end-to-end at the network level. The failure-*reason* differentiation
(timeout vs. refused vs. 401) stays a mocked unit test (O2) since a real
local Ollama container can't be made to time out or reject on 401 on demand
without the test becoming flaky or slow — that's the "cheapest test that
would fail" call here.

**T1 — Ephemeral `ollama/ollama` container fixture + live test**
(depends on O2 + O4; can start as soon as those two are stable)
- **Changes**: New `tests/integration/test_remote_ollama_connection.py`
  plus fixtures in a new `tests/integration/ollama_live/conftest.py`,
  following `tests/integration/tools/conftest.py`'s existing convention
  **exactly** (plain `docker` SDK, not `testcontainers` — this repo already
  has that convention for Docker-backed fixtures, no reason to introduce a
  second one for one feature): a session-scoped fixture that
  `docker_client.containers.run("ollama/ollama:latest", ports={"11434/
  tcp": None}, detach=True)`, polls the container's mapped port until
  `GET /api/tags` responds (short timeout loop, same shape as this repo's
  existing container-readiness polling), yields the resolved
  `http://127.0.0.1:<mapped_port>` base URL, then stops+removes the
  container unconditionally in a `finally` — implicitly `live_tools`-marked
  by only ever being requested from a `live_tools` test, same as the
  existing Kali fixtures. No model is pulled into it (`list()` on an empty
  server already proves reachability; pulling a real model would make this
  test slow and bandwidth-heavy for no added assertion value).
  - `test_connection(url, api_key=None)` against the running container
    returns `reachable=True` with a `latency_ms` (loose upper-bound
    assertion, not an exact value — container I/O on CI varies).
  - `save_connection(mode="remote", remote_url=<container url>)` then
    `ollama_manager.list_models()` succeeds against the real container
    (proves `reconfigure`'s rebuilt `AsyncClient` actually points at the
    new host, not just that the DB row changed).
  - `test_connection` against a URL with no listener at all (a closed local
    port, not the container) returns `reachable=False` with the
    "connection refused" reason, end-to-end through the real httpx/asyncio
    exception path (the one thing worth confirming against the real stack
    rather than a mock, since this is exactly the exception-type mapping
    O2's unit tests assert in isolation).
- **Test**: this subtask *is* the test — no separate test for the test.
  Run explicitly via `uv run pytest -m live_tools`, excluded from the
  default suite per the existing `addopts` convention, same as every other
  Docker-dependent test in this repo.
- **Difficulty / model**: Hard — Sonnet. Container lifecycle/readiness-
  polling code is exactly the kind of thing that's subtly flaky if the
  poll loop or cleanup is wrong (an orphaned `ollama/ollama` container left
  running is a worse outcome than a failed assertion) — follow the existing
  `tools/conftest.py` cleanup pattern precisely rather than inventing a new
  one.

## Sequencing

1. **E1** and **O1** first, in parallel — no shared files, nothing else
   depends on anything but these two.
2. **O2** after E1 + O1 (needs the encryption service and the schema/DB
   methods). The highest-risk backend subtask — give it full attention on
   its own, as B2 got in Milestone 2's plan.
3. **O3** after O2 (needs its typed exceptions). **O4** after O1, can run in
   parallel with O2/O3 (different files: `ollama_manager.py`/`main.py` vs.
   `connection_service.py`/`connection_router.py`).
4. **O5** after O4 (needs `ollama_manager.base_url`/`.headers` to exist).
5. **F1** after O3 lands on a running backend. **F2** after F1 (needs the
   regenerated `OllamaConnectionPublic` type for the new store state).
6. **F3** after F2's store additions specifically (`store.ollama_connection`/
   `setOllamaConnection`/`loadOllamaConnection`) — not the rest of F2 — so it
   can start as soon as that small store change lands, without waiting on
   the full `ConnectionSettings.vue` component. **F4** (model-mismatch
   warning) depends on F2 the same way the original draft had it (needs
   `aiModelsManager.refreshInstalledModels()` wired into Save) — independent
   of F3, different files, runs in parallel with it.
7. **F5** last, once F2 + F3 + F4 all land.
8. **T1** after O2 + O4 are both stable — independent of the dashboard side
   (Part F) entirely, can run in parallel with it.

Launch E1 and O1 together first. Launch O3/O4 together once O2 lands (O4
only actually needs O1, but sequencing it alongside O3 keeps the backend
work in two clean batches rather than three). Launch T1 alongside whichever
backend batch is in flight, since it doesn't depend on the dashboard's own
progress. Launch F3 and F4 together once F2's store piece lands.

## Open questions

- **Remote call timeout** — resolved in this plan's Assumptions: 120s for a
  saved Remote connection's real agent traffic, 15s for the Test Connection
  dry run. Confirm with the user if either feels wrong in practice once T1
  is running against a real cold endpoint, not just the local container.
- **`APP_ENCRYPTION_KEY` provisioning** — resolved differently from the
  spec's own suggested default (generated once by a developer/operator at
  implementation time): per Scope note point 5, the backend now generates
  and persists it itself on first boot, so the user never edits any `.env`
  file to use Remote. Rotation for an already-encrypted row stays out of
  scope per the spec, unless the user raises it.
- **Whether `OllamaConnectionTestRequest`/`Result` need dashboard-side
  validation beyond "URL non-empty"** (e.g. rejecting a non-`https://` URL
  client-side) — the spec only requires rejecting empty; a stricter check
  can be added in F2 if the user wants it when reviewing that subtask's
  screenshots.
