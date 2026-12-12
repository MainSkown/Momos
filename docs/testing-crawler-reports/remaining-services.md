# Crawler report: `backend/src/services/{project,target,vulnerability,test_session,kali,ollama}_service.py`

All six files read in full. Schema and singleton facts were checked with a read-only grep of `schemas/` and `core/`.

## project_service.py

Plain CRUD except `add_project` and `update_project_settings`.

- **`add_project` (mocked db_manager)**
  - WHAT: The project is created, then `get_project_settings(project.id)` is fetched, then `base_model_name` and `parsing_model_name` are set and `update_project_settings` is called. Test that the returned settings carry the two model names, and that the project id passed to `get_project_settings` is the id from the created project.
  - WHY: This is a multi-step write with no transaction. If the settings step fails, an orphan project remains. The test should pin down the current behavior and make the gap visible.
  - WHAT (edge): If `get_project_settings` returns `None` (settings row not auto-created), the code raises `AttributeError` on `settings.base_model_name`. Test that case explicitly.
  - Tier: mocked dependency.
- **`update_project_settings` (mocked db_manager)**
  - WHAT: `ProjectSettings(**settings.model_dump())` is built from a `ProjectSettingsBody`, which carries `project_id` and the base fields. Test that the body fields reach `db_manager.update_project_settings` unchanged, and that the return value is passed through.
  - WHY: This is the only conversion between the request body and the table model. A field added to the body but not the model (or the reverse) would be silently dropped or fail validation.
  - Tier: mocked dependency.
- Plain passthroughs (not worth edge-case tests): `get_projects`, `get_project_settings`, `delete_project`.

## target_service.py

This file has the most real logic.

- **`update_target` port validation (mocked db_manager)**
  - WHAT: Ports outside 1..65535 raise `ValueError`. Test boundaries 0, 1, 65535, and 65536. Also test an empty list, which should pass.
  - WHAT (edge): `Target.ports` is typed `List[ValidPort] | None` in `target_scheme.py`. If `ports` is `None`, the generator in `all(...)` raises `TypeError`, not `ValueError`. Test `ports=None`. The expected behavior should be decided first, because this is likely a real bug.
  - WHY: Out-of-range ports are the main input-validation guarantee of this service. The `None` case is a real crash path.
  - Tier: pure unit for validation, plus one assertion that `db_manager` is not touched when validation fails.
- **`update_target` IPv4 and IPv6 validation**
  - WHAT: Check the following inputs:
    - A valid IPv4 string passes.
    - An IPv6 string in the `ipv4` slot raises.
    - `""` (empty string) raises, because `is not None` is true for it. Decide whether empty should mean "clear" before writing this test.
    - Leading-zero IPv4 such as `"010.0.0.1"` is rejected on modern Python. Pin this to the running Python version.
    - IPv6 with a zone id such as `"fe80::1%eth0"` is accepted by `ipaddress` on Python 3.9+.
    - An IPv4 string in the `ipv6` slot raises.
    - `None` for either field is skipped.
  - WHY: These are the cases where a typo or a copy-paste from the wrong field would otherwise be saved to the database.
  - Tier: pure unit.
- **`update_target` ordering and existence check (mocked db_manager)**
  - WHAT: Validation runs before `db_manager.get_target`. A bad port on a nonexistent target should raise the port error, not "does not exist". A valid payload for a nonexistent id should raise "Target does not exist" and must not call `update_target`.
  - WHY: Pins the order so that an unrelated refactor does not change which error the API returns.
  - Tier: mocked dependency.
- **`add_target` (mocked db_manager)**
  - WHAT: A non-UUID `project_id` raises `ValueError` from `uuid.UUID(...)` before the db is touched. Also check that `ports` is always stored as `[]` regardless of input.
  - WHY: The UUID conversion is the only input check on the create path, and it is what turns a bad path parameter into an error.
  - Tier: pure unit.
- Plain passthroughs: `get_all_targets` and `delete_target`. These do not need edge-case tests.

## vulnerability_service.py

- **`update_vulnerability` field preservation (mocked db_manager)**
  - WHAT: Pass a `VulnerabilityBase` payload that differs from the existing row, then assert that the value passed to `db_manager.update_vulnerability` keeps the existing `id`, `found_in`, `related_to_project`, `found_by_model`, and `created_at`. The payload fields should be the ones that change.
  - WHY: This is the field-preservation rule. A regression here would let a client rewrite provenance (which target it was found in, which model found it, or its creation time). `VulnerabilityBase` does not declare those fields, so the `Vulnerability(**data.model_dump(), id=..., ...)` call does not collide. Keep a test so that adding one of those fields to `VulnerabilityBase` fails loudly instead of raising `TypeError: got multiple values`.
  - WHAT (edge): `db_manager.get_vulnerability` returns `None`, so the call raises `ValueError` with the id in the message, and `update_vulnerability` is not called.
  - Tier: mocked dependency.
- **`get_all_in_project` and `delete_vulnerability`**: plain passthroughs. No edge-case tests needed.

## test_session_service.py

- **`get_session_detail` derived counts (mocked db_manager)**
  - WHAT:
    - A session with no vectors returns every `AttackVectorStatus` key set to 0, and `vulnerability_count` 0.
    - Several vectors with the same `linked_vulnerability_id` count as 1 in `vulnerability_count`.
    - Vectors with `linked_vulnerability_id=None` are excluded from `vulnerability_count` but still counted in `vector_counts`.
    - A mix of statuses gives the right per-status totals, and the sum of `vector_counts` equals the number of vectors.
  - WHY: The counts are derived at read time, so this function is the only place they can go wrong. The distinct-vulnerability count is the easiest one to get wrong with a plain `len`.
  - Tier: mocked dependency. The logic itself could run as a pure unit with fake vector objects.
- **`get_session_detail` missing session**
  - WHAT: Raises `SessionDoesNotExistException` with the session id. `get_attack_vectors_for_session` must not be called.
  - Tier: mocked dependency.
- **`get_session_attack_vectors`, `get_session_runs`, `get_session_logs`**
  - WHAT: Each raises `SessionDoesNotExistException` for a missing session and does not call its db query. Test with a mock that asserts "not called".
  - WHAT (edge for `get_session_logs`): When `limit` and `offset` are not supplied, the defaults are `DEFAULT_LOG_PAGE_SIZE` and 0, and they are passed through.
  - WHY: The existence gate is the only logic in these methods. Without it, a wrong session id returns an empty list instead of a 404.
  - Tier: mocked dependency.
- **`delete_session` outcome guard (mocked db_manager)**
  - WHAT: A session with `outcome == RUNNING` raises `SessionIsRunningException` and `delete_test_session` is not called. Every other `TestSessionOutcome` value (`PAUSED`, `FINISHED`, and the remaining values in the enum) is deleted. Parametrize over the full enum so a new value added later is caught.
  - WHAT (order): A missing session raises `SessionDoesNotExistException` before the running check.
  - WHY: Deleting a running session would orphan an agent that is still writing rows.
  - Tier: mocked dependency.
- **`get_sessions_for_project`**: passthrough of the `target_id` and `outcome` filters. No edge-case tests needed.

## kali_service.py

This file is mostly lookups over the in-memory registries (`kali_user_registry`, `kali_registry`).

- **`get_client` (mocked registries)**
  - WHAT:
    - An active user is returned with `pending` unset.
    - A pending user is returned with `pending=True`.
    - An id present in both lists returns the active entry (the active check runs first).
    - An unknown id returns `None`.
    - Comparison is by `str(...)`, so a UUID in uppercase will not match a lowercase string. Decide whether that is intended and test it.
  - WHY: The active-over-pending precedence and the string comparison are the two behaviors that are easy to break in a refactor.
  - Tier: pure unit or mocked dependency, depending on how the registries are patched.
- **`get_client_for_project` (mocked registry)**
  - WHAT: `None` passes through as `None`. A `(client_id, pending)` tuple is converted to `KaliUser` with `client_id` as a string and `pending` preserved.
  - Tier: mocked dependency.
- **`create_client` (mocked registry)**
  - WHAT: The returned `KaliUser` is built from the registry's return value. `pending` is left unset, even though a newly created client might be pending. Confirm which is intended.
  - WHAT (type check): `KaliUser.client_id` is declared as `str`. If the registry's `create_user` returns a `UUID`, pydantic v2 will not coerce it, and this raises `ValidationError`. Check the registry return type and test with it.
  - Tier: mocked dependency.
- **`list_sessions` (async, mocked registry)**
  - WHAT:
    - When no active user exists for the project, returns `[]` and does not call `user.list_sessions()`.
    - A pending-only project returns `[]`, because `get_active_user_for_project` ignores pending users. Test this, since the pending case is the one most likely to be changed by accident.
    - Otherwise, each session maps to `ConsoleSessionInfo(name, user)`.
  - Tier: mocked dependency (async).
- **`get_status` (mocked registries)**
  - WHAT: Test the combinations of `has_manager` (true or false) and `get_build_status` (None or set):
    - With no build status, `building` is false, and `stage` and `target_id` are `None`.
    - With a build in progress but no manager, `building` is true and `active` is false.
    - `stage` and `target_id` are taken from the build status when it is present.
  - Tier: mocked dependency.

## ollama_service.py

This file has the most concurrency and state. Most tests need to mock `ollama_manager`, `db_manager`, and `ws_registry`.

- **`download_model` duplicate check (async, mocked)**
  - WHAT: Two concurrent `download_model("x")` calls must result in one queued entry. The check for "already queued" runs before `await cls.get_models_list()`, and the append runs after it. Both coroutines can pass the check during the await. Write a test that runs two calls with `asyncio.gather` and asserts `_queued_models` holds one entry.
  - WHY: This is a real check-then-act race. It would queue the same model twice, and the second pull would fail or waste bandwidth. This is probably a bug and the test should be written to expose it.
  - WHAT (edge): A model currently in `_current_download` raises `ValueError`. A model already present in the Ollama list raises `ValueError`.
  - WHAT (error type): `get_models_list` wraps any exception in `RuntimeError`, so if Ollama is unreachable, `download_model` raises `RuntimeError` and not `ValueError`. Test whichever behavior the API layer expects.
  - Tier: mocked dependency (async).
- **`_download_worker` (async, mocked `ollama_manager.pull_model` and `ws_registry`)**
  - WHAT:
    - Models are pulled in FIFO order.
    - `_current_download` is set to the model being pulled and reset to `None` in `finally`.
    - A pull that raises does not stop the worker. The next queued model still runs, and `task_done` is called for the failed one.
    - Each progress item is sent as a `ModelPullingUpdate` on `ws_registry`.
    - The worker exits when the queue is empty and `_ensure_worker_running` starts a new one later.
  - WHY: A regression that drops `task_done` or leaves `_current_download` set after a failure would block the queue forever, or make the UI show a download that is not running.
  - Tier: mocked dependency (async). Use `asyncio` with real `Queue` and a fake async generator for `pull_model`. The fake is not real I/O.
- **`_ensure_worker_running`**
  - WHAT: Starts a task when `_worker_task` is `None` or done. Does not start a second task when one is still running.
  - Tier: mocked dependency (async).
- **`get_models_list` (async, mocked `ollama_manager`)**
  - WHAT:
    - `size_gb` is `round(size / 1024**3, 2)`. A missing `size` attribute yields 0.
    - `details` is `None` gives `family=""` and `parameters_size_b=0.0`.
    - Parameter sizes are parsed through `parse_parameter_size`. Note that a value such as `"137M"` parses to `0.0`, because the regex only matches `B`. Test this so the behavior is visible.
    - Any exception from `list_models` or `show` raises `RuntimeError` with the original message.
  - WHY: The UI shows these numbers directly. Unit conversion and the `None`-details fallback are where bugs appear.
  - Tier: mocked dependency (async).
  - Note: this does one `show()` call per model, so one failing `show()` fails the whole list. Decide whether that is intended.
- **`get_download_queue`**: returns a copy of `_queued_models`. One test that mutating the returned list does not change internal state is worth keeping.
- **`delete_model` ordering (async, mocked)**
  - WHAT: If `ollama_manager.delete_model` raises, `db_manager.clear_model_references` is not called. If it succeeds, `clear_model_references(model_name)` is called with the same name.
  - WHY: The comment in the source says project settings must not point at a deleted model. If the order is reversed, a failed delete would leave settings cleared while the model still exists.
  - Tier: mocked dependency (async).
  - Gap to consider: deleting a model that is queued or currently downloading does not remove it from the queue. Decide whether that should be tested as a current behavior or as a bug.

## Testability blockers

1. **Import-time singletons.** These are constructed when the module is imported:
   - `core/database_manager.py:900`: `db_manager = DatabaseManager(settings.database_url)`
   - `core/ollama_manager.py:111`: `ollama_manager = OllamaManager()`
   - `core/kali_integration/kali_registry.py:111`: `kali_registry = KaliRegistry()`
   - `core/kali_integration/kali_user.py:229`: `kali_user_registry = KaliUserRegistry()`

   Each service imports these by name (for example `from src.core.database_manager import db_manager`), so tests must patch the name in the service module, such as `src.services.target_service.db_manager`. Patching `src.core.database_manager.db_manager` has no effect. Importing `src.core` also loads `settings`, and it is not yet confirmed whether `DatabaseManager.__init__` connects to a database. Check this before writing tests, because a real connection at import time would make these unit tests depend on I/O.
2. **Class-level mutable state in `OllamaService`.** `_download_queue` (an `asyncio.Queue`), `_queued_models`, `_current_download`, and `_worker_task` are shared across all tests. Each test needs a fixture that resets all four, and the worker task should be cancelled between tests. The queue is created at import time, so on Python versions before 3.10 it may bind to the wrong event loop. Confirm the Python version the project targets.
3. **`kali_service` and `ollama_service` import `ws_registry`, `kali_registry`, and related modules at import time.** Patching is possible but the import chain pulls in most of the backend. Consider a `conftest.py` that stubs these modules in `sys.modules` if test startup is slow or has side effects.
4. **`TestSessionDetailResponse(**session.model_dump())`** depends on `TestSession` and `TestSessionResponse` having no field name collisions with `vector_counts` or `vulnerability_count`. It is safe today, but a test that builds the response from a real `TestSession` object would catch a future collision.

No testability blocker found in `vulnerability_service.py` beyond blocker 1.
