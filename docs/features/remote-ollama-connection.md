# Remote Ollama connection

## Summary
Today Momos can only talk to the single Ollama instance wired up in `docker-compose.yml`
(`OLLAMA_HOST`/`OLLAMA_PORT`, assembled into a plain `http://` URL, no auth). This feature
lets the backend instead point at a remote Ollama server — e.g. one hosted on a Hugging
Face Space — so the user can run bigger/more powerful models than their local hardware
supports. The connection is switchable at runtime from a new Settings tab, not just at
deploy time via `.env`.

## Goals
- Point the backend at a remote Ollama endpoint (any `https://` URL), with an optional
  bearer API key for endpoints that require auth.
- Switch between Local and Remote from the dashboard without redeploying or editing `.env`.
- Keep today's Local behavior byte-for-byte unchanged as the default/fallback.

## Non-goals
- Per-project Ollama endpoints — this is one global connection for the whole backend.
- Multiple simultaneous endpoints / load-balancing across them.
- Momos provisioning or securing the remote side (standing up the HF Space, putting a
  reverse proxy or auth in front of it) — that's the user's responsibility outside Momos.

## Changes

### Backend / API
- [ ] New `OllamaConnectionSettings` SQLModel table (singleton row, like the existing
      idempotent-`ALTER TABLE` pattern in `database_manager.py`): `mode: Literal["local",
      "remote"]`, `remote_url: str`, `remote_api_key_encrypted: bytes | None`. Seed the
      singleton row to `mode="local"` on first run so existing deployments are unaffected.
- [ ] Add `cryptography` as a backend dependency (not currently installed) and use
      `Fernet` symmetric encryption to encrypt the API key before it's written and decrypt
      it only in memory when building request headers. The Fernet key itself comes from a
      new required env var (e.g. `APP_ENCRYPTION_KEY` in `config.py`'s `Settings`,
      generated once with `Fernet.generate_key()` and put in `.env`, never committed). The
      backend fails fast at startup if a remote connection is configured but this env var
      is missing, rather than silently falling back to storing the key unencrypted.
- [ ] New service/router (e.g. `connection_service.py` / `connection_router.py`) exposing:
  - `GET /ollama/connection` — current mode + remote URL (never returns the key itself).
  - `PUT /ollama/connection` — save a new mode/URL/key. Rejects with 409 if any agent slot
    is currently in use (see Behavior details).
  - `POST /ollama/connection/test` — dry-run: given a URL + optional key (not yet saved),
    attempt `ollama_manager.list_models()`-equivalent against it and report reachable/
    unreachable + latency + error reason. Used by the Test Connection button before Save.
- [ ] `OllamaManager` (`ollama_manager.py`) stops building its `AsyncClient` once at import
      time. It instead resolves the current connection (local env values or the saved
      remote row) on each call, or exposes a `reconfigure(url, headers)` called whenever
      `PUT /ollama/connection` saves successfully.
- [ ] `Agent.__init__` (`agent.py:301`) stops caching `settings.ollama_url` as the only
      source — it reads the same resolved connection, and `ChatOllama` is constructed with
      `client_kwargs={"headers": {"Authorization": f"Bearer {key}"}}` when a remote API key
      is set (langchain_ollama's `ChatOllama` already supports this via `client_kwargs`/
      `async_client_kwargs`, confirmed in `chat_models.py`).
- [ ] `config.py`'s `ollama_url` property stops assuming `http://host:port` for everything;
      Local mode keeps using `OLLAMA_HOST`/`OLLAMA_PORT` exactly as today, Remote mode uses
      the full saved URL (any scheme) as-is.
- [ ] Switch guard: `PUT /ollama/connection` checks the same agent-slot accounting
      `agent_service.py` already uses for `GLOBAL_MAX_CONCURRENT_AGENTS`, and refuses the
      switch with a 409 + "N agent(s) currently running" message if any slot is occupied.

### UI / frontend
- [ ] New "Connection" tab in `SettingsDialog.vue`, alongside the existing AISettings tab.
- [ ] Fields: Local/Remote radio, URL text field (Remote only), API key field (Remote only,
      masked like a password input), Save button, Test Connection button.
- [ ] Test Connection calls `POST /ollama/connection/test` with the currently-typed
      (unsaved) values and shows a status line: reachable (+ latency) or unreachable (+
      reason — timeout, auth failure, DNS/connection refused).
- [ ] Save calls `PUT /ollama/connection`. On the 409 "agents running" response, show that
      message instead of saving (don't silently no-op).
- [ ] `ProjectSettingsPage.vue` / `ModelPickerDialog.vue`: after fetching the installed
      model list for the *current* connection, compare it against the project's saved
      model name fields (`base_model_name`, `parsing_model_name`, and the four
      multi-agent role model fields) and show an inline warning next to any field whose
      saved model isn't in the installed list — e.g. "model-x is not available on the
      current connection". This reuses the existing `aiModelsManager.installed_models`
      data that's already fetched; no new endpoint needed for this check.

### Data / configuration
- [ ] No changes to `docker-compose.yml` or `.env` — the local `ollama` container keeps
      starting unconditionally, mode and remote details live in the DB, not env vars.

## Behavior details
- **Mode semantics**: Local mode is exactly today's behavior — `OLLAMA_HOST`/`OLLAMA_PORT`
  from `.env`, no auth header, nothing user-editable. Remote mode is fully user-supplied:
  any URL + optional key, validated only by the Test Connection call and by actually trying
  to reach it.
- **Switching while agents run**: blocked outright (not "allowed, in-flight runs just
  fail"). The user picked this to avoid ever yanking the endpoint out from under a live
  pentest session — finish or stop running agents first, then switch.
- **Model mismatch surfaces immediately**, not just at run-start: opening Project Settings
  or the Model Picker after a connection switch should show which previously-selected
  models are now missing, rather than only failing when a run actually starts.
- **Secret storage**: the remote API key is encrypted at rest (`Fernet`, key from
  `APP_ENCRYPTION_KEY`) from the first version of this feature — this is the one place in
  the project that departs from the existing "plaintext credentials in `.env`" precedent,
  deliberately. See Decisions below for why.

## Edge cases
- Remote endpoint unreachable mid-run (network blip, HF Space put to sleep) → the agent's
  LLM call fails like any other Ollama outage already does today; no new error handling
  needed beyond what exists.
- Test Connection against a sleeping/cold HF Space → should not be mistaken for "broken";
  the test should report the actual error (timeout vs. refused vs. 401) rather than a
  generic failure, so the user can tell "it's waking up" apart from "wrong URL/key".
- Saving Remote with an empty URL → reject client-side before even calling the API.
- Switching back to Local after using Remote → previously-selected models that only exist
  on the remote endpoint become "missing" on Local, same warning treatment as the
  Local→Remote direction.

## Acceptance criteria
- With no settings row present (fresh/existing DB), the backend behaves exactly as it does
  today — talks to the docker-compose `ollama` service, no auth header sent.
- Setting Remote to a reachable `https://` URL + key in the Connection tab, saving, and
  then opening the Model Picker lists that remote server's models.
- Attempting to save a connection change while an agent is running returns a visible error
  and the connection is not changed.
- Opening Project Settings after switching connections shows a warning on any model field
  whose saved model name isn't installed on the now-active connection.
- `POST /ollama/connection/test` against a wrong URL/key reports a specific failure reason,
  not just a generic error.

## Decisions
- **API key encrypted at rest from the first version, not deferred**: initially scoped as
  "plaintext now, encrypt later" to match the project's existing no-encryption precedent,
  but the user explicitly rejected that — the concern is forgetting to come back and
  encrypt it once something goes wrong, so the right scope is to just do it now rather
  than rely on a TODO being remembered. This is the one deliberate exception to how every
  other credential in this project is currently stored.
- **Single global connection, not per-project**: matches how the backend already only runs
  against one Ollama instance; per-project endpoints would be a much bigger change for a
  use case nobody asked for here.
- **Block switching while agents run**, over "switch immediately and let in-flight calls
  fail": chosen to avoid any half-finished pentest run caused purely by a settings change.
- **Local container always starts regardless of mode**: chosen over adding a compose
  profile, to keep `docker-compose.yml` and the run command unchanged.

## Open questions
- Exact timeout used for Remote calls (WAN latency + a possibly-cold HF Space may need a
  longer read timeout than Local's effectively-instant default); a generous default (e.g.
  120s) is reasonable but not yet confirmed with the user.
- How `APP_ENCRYPTION_KEY` gets provisioned/rotated in practice (generated once and added
  to `.env` by the user at implementation time is the obvious default, but rotation —
  what happens to an already-encrypted key in the DB if this env var ever changes — isn't
  designed yet; out of scope unless it comes up).

## Relevant code
- `backend/src/core/config.py` — `Settings`, `ollama_url` property (currently
  `OLLAMA_HOST`/`OLLAMA_PORT` → `http://host:port`).
- `backend/src/core/ollama_manager.py` — `OllamaManager`, module-level singleton built
  once at import time from `settings.ollama_url`.
- `backend/src/core/agent/agent.py:301` — `self.ollama_url = settings.ollama_url`, and the
  `ChatOllama(base_url=..., ...)` construction further down (~line 1225).
- `backend/.venv/lib/python3.12/site-packages/langchain_ollama/chat_models.py` —
  confirms `client_kwargs`/`async_client_kwargs` as the mechanism for custom headers
  (bearer auth) on `ChatOllama`.
- `backend/src/core/database_manager.py` — idempotent `ALTER TABLE ... ADD COLUMN IF NOT
  EXISTS` migration pattern to follow for the new settings table (no Alembic in this repo).
- `backend/src/schemas/project_scheme.py` — `ProjectSettingsBase`/`ProjectSettings`, the
  existing per-project SQLModel pattern and the "empty string = not chosen yet" convention
  for model name fields.
- `backend/src/routers/ollama_router.py`, `backend/src/services/ollama_service.py`,
  `backend/src/schemas/ollama_scheme.py` — existing model list/pull/delete endpoints that
  need to keep working unchanged against whichever connection is active.
- `dashboard/src/components/Settings/SettingsDialog.vue` — where the new Connection tab
  gets added alongside the existing AISettings tab.
- `dashboard/src/components/Settings/AISettings.vue`, `AIBox.vue` — existing model
  browser/picker UI, unaffected except that it now reflects whichever connection is active.
- `dashboard/src/components/ProjectSettingsPage/ModelPickerDialog.vue`,
  `ProjectSettingsPage.vue` — where the "model not available on current connection"
  warning gets added.
- `dashboard/src/store/momos_store.ts`, `dashboard/src/components/tools.ts`
  (`aiModelsManager`) — existing installed-models fetch/cache to reuse for the mismatch
  check.
- `docker-compose.yml` — local `ollama` service definition, left unchanged.
