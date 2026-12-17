# Implementation Plan — Download any model / import local weights

Spec: none written. This follows the precedent of `milestone-3b-model-quantization-selection.md` (a smaller addition requested directly). Per CLAUDE.md rule 1 nothing is implemented until this plan is accepted.

## Motivation

Today the AI settings grid only offers what is in `backend/models_list.json` (plus anything already installed in Ollama). A user who wants a model outside the curated list has no way to get it from the dashboard. Two ways in are wanted:

1. **By name**: type any Ollama model name (e.g. `llama3.3:70b`, `hf.co/user/repo:Q4_K_M`) and have it pulled.
2. **From weights**: use a GGUF file the user already has, without uploading it through the browser. A git-ignored `data/models/` folder is mounted into the backend container; the dashboard lists the files in it and imports the chosen one.

## What the code already gives us (verified by reading it)

- `POST /ollama/model` → `OllamaService.download_model(model_name)` already accepts **any** string. The backend never checks it against the catalogue, so by-name download is mostly a UI gap.
- Models installed but not in the catalogue already appear in the grid (`AISettings.vue` `mergedModels` appends them), so a custom model needs no new card logic.
- Downloads run through one serial queue (`OllamaService._download_queue`) and report progress via the `ModelPullingUpdate` websocket message. The dashboard store (`momos_store.ts` `_downloadModelHook`) consumes it.
- `ollama` 0.6.x `AsyncClient` has `create_blob(path)` (hashes the file, uploads it over HTTP to `/api/blobs/sha256:…`) and `create(model, files={filename: digest}, stream=True)`. Because the upload goes over HTTP, **the Ollama container needs no shared volume, and import also works against a Remote Ollama connection** (Milestone 3). Only the backend needs to see the data folder.

## Gaps this plan fixes along the way

- **Download failures are invisible.** `_download_worker` catches the exception and only `print`s it. The dashboard keeps showing a progress bar forever. A typo'd model name would hit this immediately, so error reporting is in scope, not optional.
- **Name matching is exact.** `llama3` vs `llama3:latest`: Ollama's list returns `:latest`, so the "already downloaded" check misses it. A pure `normalize_model_name()` fixes this for user-typed names.

## Design

**Backend**
- `settings.MODELS_DIR` (default `/data/models`). `docker-compose.yml` mounts `./data/models:/data/models:ro` into `momos-backend`. `data/` is git-ignored, with a `.gitkeep` under `data/models/` so the folder exists on a fresh clone.
- New endpoint `GET /ollama/local_weights` returns the `.gguf` files in that folder (`filename`, `size_gb`) plus the directory path (so the UI can say where to put files).
- New endpoint `POST /ollama/model/import` takes `{model_name, weights_file}` and returns 202. `weights_file` is a bare filename. It is resolved inside `MODELS_DIR` and rejected if it is a path, `..`, a symlink escaping the folder, or not `.gguf`.
- `OllamaManager.import_weights(model_name, path)` does `create_blob` then `create(files=..., stream=True)`, yielding the same `OllamaDownloadProgress` shape as `pull_model`.
- The service queue holds jobs (`name` + optional `weights_file`) instead of bare names, so pulls and imports share one serial queue. They are both heavy, and one at a time is the existing behavior. The public `OllamaQueueDetails` stays name-based, so the frontend queue view is unchanged.
- Worker failures broadcast a `ModelPullingUpdate` with `status="error"` and an `error` message instead of just printing.
- `create_blob` has no byte progress, so for large files the UI shows status text (`hashing`, `uploading`) with an indeterminate bar, then real byte progress once `create` starts.

**Dashboard**
- An "Add model" button in the AI settings toolbar opens a dialog with two tabs: **From Ollama** (name input, link to ollama.com/library, Pull button) and **From local file** (list of files from the data folder, name input prefilled from the filename, Import button; empty state explains the folder path).
- Store: `downloadModel` surfaces the 409/422 message, a new `importModel` action, and the WS hook handles `status="error"` (remove from queue, toast with the message).

## Subtasks

Each backend test is written first and seen failing (rule 2).

### Backend

| # | Change | Test (written first) | Difficulty / model |
|---|---|---|---|
| B1 | `MODELS_DIR` in `config.py`; compose mount; `.gitignore` `data/models/*` (keep `.gitkeep`); `.env.example`/README note | Unit: `Settings` default and env override (extend the existing config/compose-env test) | Easy — Haiku |
| B2 | `normalize_model_name()` pure function (strip, reject empty/whitespace/control chars, append `:latest` when no tag, leave `hf.co/...:tag` and `host:port/...` alone) | Unit: table of inputs → outputs / `ValueError` | Easy — Haiku |
| B3 | `local_weights.py`: `list_weights(dir)` and `resolve_weights_file(dir, filename)` (traversal-safe) | Unit with `tmp_path`: lists only `.gguf`, ignores subdirs; rejects `../x.gguf`, `/etc/passwd`, `a/b.gguf`, a symlink pointing outside, non-gguf, missing file | Hard — Sonnet (security-adjacent; adversarial cases listed up front) |
| B4 | `OllamaManager.import_weights` | Unit with fake client: `create_blob` called with the path, `create` called with `files={filename: digest}` and `stream=True`, progress mapped to `OllamaDownloadProgress`, client errors wrapped like `pull_model`'s | Hard — Sonnet |
| B5 | `OllamaService`: job queue (pull or import), `import_model()`, normalized names in `download_model`, error broadcast from the worker | Unit (extends `test_ollama_service.py`): import job calls `import_weights` not `pull_model`; failed job broadcasts `status="error"` and the worker continues with the next job; duplicate/already-installed still 409; queue details unchanged for pulls | Hard — Sonnet (queue/concurrency state; existing tests must stay green) |
| B6 | Router: `GET /ollama/local_weights`, `POST /ollama/model/import`; schemas `LocalWeightsList`/`ImportModelRequest`; `error` field on `OllamaDownloadProgress` | Unit (extends `test_ollama_router.py`): 202 happy path; 400 bad filename; 404 missing file; 409 duplicate; 422 bad model name | Easy — Haiku (mirrors the existing endpoints) |
| B7 | Regenerate the dashboard API client (`yarn api:sync`) | n/a (generated) | Easy — Haiku |

### Plan amendment — found while preparing F1 (needs re-approval)

B5 made the server normalize typed names (`llama3` becomes `llama3:latest`), and the websocket progress updates carry the normalized name. The 202 responses still echo the name as typed, and the dashboard store's per-model hook matches progress by exact name. A model typed without a tag would therefore never match its own progress updates: it would stay "queued" forever and a failure would never surface. Catalogue names always carry a tag, so only the new flow breaks. Re-implementing the normalization in the dashboard is rejected: it would make two sources of truth.

| # | Change | Test (written first) | Difficulty / model |
|---|---|---|---|
| B8 | `OllamaService.download_model` and `import_model` return the normalized name. Both POST routes answer 202 with `{status, message, model_name}` where `model_name` is the normalized name, declared as a response schema (`ModelJobAccepted`) so the generated client is typed. | Unit (service): `download_model("llama3")` returns `"llama3:latest"`, as does `import_model`. Router: the 202 body's `model_name` is the service's return value (update the existing happy-path test that asserts the exact body) | Easy — Haiku |
| B7b | Regenerate the dashboard client again (same offline procedure as B7) | n/a (generated) | Easy — Haiku |

F1 then uses the returned `model_name` as the queue and hook key.

### Dashboard

| # | Change | Test (written first) | Difficulty / model |
|---|---|---|---|
| F1 | Store: `importModel`; WS hook handles `status="error"`; `downloadModel` error carries the server message | Vitest in `momos_store.spec.ts`: error update removes the queue entry and reports the message; `importModel` posts the right body and hooks the queue | Hard — Sonnet |
| F2 | `AddModelDialog.vue` (two tabs, validation, empty state for no files) using `reusable/Dialog.vue` and the existing `main.css` classes; "Add model" button in `AISettings.vue` | `@vue/test-utils`: Pull disabled on empty name; Pull calls `downloadModel` with the typed name; file list renders from the API; Import calls `importModel` with filename and name; empty state shown with zero files | Hard — Sonnet (invoke the `momos-ui` skill) |
| F3 | i18n strings for every locale file in `src/i18n/locales` | Covered by F2's rendered-text assertions | Easy — Haiku |

### Visual review (rule 5)

After F2, screenshot and publish as **one Artifact**: button in the toolbar; dialog (both tabs) default, empty folder, files listed, long filenames, validation error, in-flight import (hashing/uploading), error toast, narrow window. Not done until you approve it.

## Sequencing

B1, B2, B3 can run in parallel → B4 → B5 → B6 → B7 → B8 → B7b → F1 → F2/F3 → visual review. Per your earlier preference I stop after each step and wait rather than chaining through.

## Assumptions

- GGUF only. Safetensors directories need multi-file handling and architecture-specific conversion on the Ollama side; out of scope.
- The GGUF carries its own chat template, which Ollama uses on import. No template, system prompt or parameter fields in the dialog.
- The "Add model" button is hidden in the project's model-picker mode (`selectable`), the same as `ConnectionSettings`: adding models is a global setting, not a per-project one.
- Imported/pulled models show up through the existing "installed but not in catalogue" path, so no catalogue changes. They carry no `recommended` tag.

## Open questions (need your call)

1. **Tool-calling check.** The agents rely on tool calling. A custom GGUF whose template doesn't support tools will import fine but fail when used. Recommendation: defer; surface it in a follow-up (read `capabilities` from `show()` after import and warn). Or include a warning now?
2. **Browser upload** as a third path (multipart to the backend)? You said the folder is enough, so I've left it out.
3. **Progress for hashing/uploading.** Indeterminate status text is the cheap option. Real byte progress would mean re-implementing `create_blob` with our own chunked hash and upload. Is the cheap option acceptable?

## Status

| Subtask | State |
|---|---|
| B1–B8, B7b | Implemented test-first; backend unit suite and dashboard type-check/tests pass. Uncommitted. |
| F1 | Implemented test-first; passes. Uncommitted. |
| F2, F3 | Visual review approved by the user (artifact "Add model dialog review", two review rounds). Uncommitted. |

### Open follow-ups (not part of the approved scope)

- **Manual check against a real Ollama:** import a small GGUF through the dialog and confirm `create(files={filename: digest})` is accepted. Every backend test uses a fake client.
- **Websocket error toast is English-only** (`momos_store.ts`). Fix either by loading the i18n instance lazily in the store or by fixing the 12 component specs that mock `vue-i18n` without `createI18n`.
- **Global `.button.is-active:hover` rule** (`main.css`) renders hovered active buttons red on red. Scoped around in `AddModelDialog.vue` only; a global fix changes other screens and needs its own review.
- **Tool-calling warning** for imported models whose chat template lacks tool support was deferred (open question 1).
