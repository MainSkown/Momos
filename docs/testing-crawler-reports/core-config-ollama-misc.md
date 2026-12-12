# Crawler report: `backend/src/core/config.py`, `ollama_manager.py`, `pipeline_modes.py`, `tool_groups.py`

Files read in full: `config.py` (~51 lines), `ollama_manager.py` (~111 lines), `pipeline_modes.py` (~17 lines), `tool_groups.py` (~126 lines). Not read: `core/__init__.py` (ollama_manager imports `settings` via `from . import settings`, so its re-export is assumed), `src/schemas` (`OllamaDownloadProgress` field types are unverified), `agent_tools.py`, and the installed `ollama` package (the `modelinfo` attribute claim in the comments was not verified against the installed version).

## /home/mainskown/Pulpit/Coding/Momos/backend/src/core/config.py

Required fields with no defaults: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST, OLLAMA_HOST, OLLAMA_PORT. Defaults: POSTGRES_PORT=5432, DEFAULT_MAX_CONTEXT_WINDOW=262144, GLOBAL_MAX_CONCURRENT_AGENTS=1.

`database_url` (line 40) and `ollama_url` (line 48).

- **database_url, special characters in credentials.** Test a password containing `@`, `:`, `/`, `#`, `?` or `%`, then parse the result with `urllib.parse.urlsplit` and assert username, password, host, port and database round-trip. The current f-string does no percent-encoding, so this fails and is a real bug (a password with `@` moves the host boundary). Fix would be `quote_plus` or `sqlalchemy.engine.URL.create`. Tier: pure unit.
- **database_url, default and override port.** Assert `:5432` when POSTGRES_PORT is unset, and that a custom port is used. Catches a dropped or misplaced port. Tier: pure unit.
- **database_url, scheme.** Assert the string starts with `postgresql://` (not `postgres://` or `postgresql+psycopg2://`), since that is what SQLAlchemy's driver resolution depends on. Tier: pure unit.
- **ollama_url, scheme-in-host misconfiguration.** With OLLAMA_HOST=`http://ollama`, the output is `http://http://ollama:11434`. Decide and pin the intended behavior (reject, or strip the scheme). Tier: pure unit.
- **ollama_url, IPv6 host.** OLLAMA_HOST=`::1` produces `http://::1:11434`, which is invalid because IPv6 needs brackets. Test whether it is supported; currently it is not. Tier: pure unit.
- **ollama_url, no https.** The scheme is hardcoded to `http://`. Worth one test that documents this if TLS reverse proxies are expected. Tier: pure unit.
- **Defaults.** Assert DEFAULT_MAX_CONTEXT_WINDOW == 262144 and GLOBAL_MAX_CONCURRENT_AGENTS == 1 when unset. Catches an accidental default change, which affects VRAM behavior. Tier: pure unit.
- **Env override and type coercion.** Assert that env values for OLLAMA_PORT and POSTGRES_PORT coerce to int, and that a non-integer raises ValidationError. Tier: pure unit (monkeypatch env, construct with `Settings(_env_file=None)`).
- **Missing required field.** Assert a missing POSTGRES_PASSWORD raises ValidationError, not a silent empty string. Tier: pure unit.
- Do not test that pydantic-settings reads `.env`. That tests the library.

## /home/mainskown/Pulpit/Coding/Momos/backend/src/core/ollama_manager.py

### capabilities_from_show_info(model_name, show_info) (line 71, pure function, the main test target)

Context-window detection (lines 86-90):
- **Real `.context_length` suffix.** Input `modelinfo={"llama.context_length": 32768}` returns 32768. Tier: pure unit.
- **Missing key falls back to 2048.** Tier: pure unit. This is the documented floor.
- **Suffix match, not substring.** A key `"llama.context_length_hint"` or `"context_length"` (no dot) must not match. Tier: pure unit.
- **Multiple `*.context_length` keys.** Vision or auxiliary encoders can add a second key. The function returns whichever comes first in dict order, which is non-deterministic relative to intent. Pin the expected key or document it. Tier: pure unit.
- **Value coercion.** A string value such as `"32768"` is cast to int. A `None` value raises TypeError from `int(None)`. Decide whether that should fall back to 2048. Tier: pure unit.
- **Attribute name regression.** Pass a real `ollama.ShowResponse` built with `model_info=...` (the alias) and assert `.modelinfo` is populated and the context is read. This pins the library contract the NOTE on lines 81-85 describes, and catches an ollama client upgrade that renames the field. Tier: pure unit using the real type, no network. This is the most valuable test in the file.
- **Reject a fake that only has `model_info`.** A SimpleNamespace exposing only `model_info` should yield 2048. Weaker than the test above; include only if it is cheap. Tier: pure unit.

Thinking detection (lines 99-106):
- **Capability list, exact membership.** `capabilities=["completion", "thinking"]` gives True. `capabilities=["completion"]` gives False. Tier: pure unit.
- **Missing or None capabilities.** `getattr(..., None) or []` should handle both without error. Tier: pure unit.
- **Name fallback, case-insensitive.** `"DeepSeek-R1-Distill"` and `"QwQ-32B"` each return True with no capabilities list. Tier: pure unit.
- **Name fallback false positives.** The comment on lines 94-98 says substring matching against Modelfile text was removed because of false positives. The name checks on lines 103-104 are still substring matches on the model name. Add a negative case with a name that merely contains the token. The current behavior is intentional or a gap; the test forces the decision. Tier: pure unit.
- **qwen3 gap.** qwen3 is not in the name allowlist. On a server that does not populate `capabilities`, qwen3 reports thinking=False. Confirm this is intended. Tier: pure unit.
- **Do not test the Modelfile-text non-match.** The function never reads Modelfile text, so such a test would be tautological. Only add one if someone introduces a substring check on template text.

### OllamaManager.__init__ and get_model_capabilities (lines 8-9, 56-68)

- **Client construction.** Assert `self.client` is an `AsyncClient` whose base URL equals `settings.ollama_url`. Tier: mocked dependency (patch `AsyncClient`). Blocked by the module-level singleton (see blockers).
- **get_model_capabilities delegates.** With `show` mocked as AsyncMock returning a fake ShowResponse, assert the return equals `capabilities_from_show_info(...)` output and `show` is called with the model name. Tier: mocked dependency.
- **show failure propagates.** When the mocked client raises, `get_model_capabilities` raises RuntimeError naming the model. Tier: mocked dependency.

### list_models, show, delete_model (lines 11-16, 48-54, 40-46)

- **Error wrapping.** Client raises ConnectionError; assert RuntimeError with the original message in its text. Tier: mocked dependency (fake client).
- **Cancellation is not swallowed.** `asyncio.CancelledError` is a BaseException, so `except Exception` should let it through unwrapped. A test asserts this, guarding against a future bare `except`. Tier: mocked dependency.
- **delete_model names the model in the error.** Tier: mocked dependency.

### pull_model (lines 18-38, async generator)

- **Happy path.** A fake async iterator yielding progress objects produces `OllamaDownloadProgress` items with the model name set. Tier: mocked dependency.
- **status None becomes empty string.** Line 30. Tier: mocked dependency.
- **Mid-stream failure.** Yield two items, then raise. Assert the first two were yielded before RuntimeError. Tier: mocked dependency.
- **None completed or total.** Passed straight into `OllamaDownloadProgress`. Verify the schema accepts None; if not, the test should expect a wrapped RuntimeError, which is currently misleading because it says "Could not pull requested model". Tier: mocked dependency.
- **Consumer early-exit.** Breaking out of the iteration should close the generator cleanly without an error. Tier: mocked dependency.

## /home/mainskown/Pulpit/Coding/Momos/backend/src/core/pipeline_modes.py

Pure constants module, so test only invariants:
- **Default is a valid mode.** `DEFAULT_PIPELINE_MODE in PIPELINE_MODE_IDS`. Catches a rename of one constant without the others. Tier: pure unit.
- **Tuple and frozenset agree.** `set(PIPELINE_MODES) == PIPELINE_MODE_IDS` and no duplicates in the tuple. Tier: pure unit.
- **Stored values are snake_case.** Assert exact values `("single_agent", "multi_agent")`. Low value, but it guards the persisted-value contract. Tier: pure unit.
- Cross-layer check against the dashboard labels ("Single Agent" / "Multi Agent") would need parsing Vue source. Not recommended, since it would be brittle. The API-boundary 400 on unknown mode belongs in project_router tests, not here.

## /home/mainskown/Pulpit/Coding/Momos/backend/src/core/tool_groups.py

### Data invariants (module constants)

- **No duplicate group ids.** `TOOL_GROUP_IDS` is a frozenset, so duplicate ids would silently collapse. Assert `len(TOOL_GROUP_IDS) == len(TOOL_GROUPS)`. Tier: pure unit.
- **No tool name in two groups.** Assert the sum of group tool-name counts equals `len(ALL_GROUPED_TOOL_NAMES)`. Tier: pure unit.
- **Always-on tools are excluded.** Assert `nmap_scan`, `searchsploit_search`, `searchsploit_view`, `run`, `new_session` are not in `ALL_GROUPED_TOOL_NAMES`. The header comment (lines 17-24) states this policy, and the interrupt gate in agent.py depends on it. Tier: pure unit.
- **Tool names match agent_tools.py.** Every name in `ALL_GROUPED_TOOL_NAMES` should match a `@tool(...)` name in agent_tools.py. The comment explicitly says these are duplicated literals with no shared constant, so drift is the main failure mode. Recommended approach: parse agent_tools.py with `ast` (no import, which would pull kali_integration). Tier: needs real I/O (reads source file).
- **Optional: frontend label drift.** The same check against the TOOL_LABELS map in AgentLogs.vue, via regex. Tier: needs real I/O. Lower priority and brittle.
- **Package overlap.** No package in any group's `packages` should also appear in BASELINE_KALI_PACKAGES. Currently true (hydra, gobuster, ftp, openssh-client, sshpass, telnet, metasploit-framework do not overlap baseline), so this guards against duplicate apt entries. Tier: pure unit.
- **Baseline has no duplicates.** Tier: pure unit.
- **Group ToolGroup is frozen.** Attempting to assign an attribute raises FrozenInstanceError. Low value; skip unless cheap.

### tool_names_for(enabled_tools) (lines 99-110)

- **None returns default-enabled groups only.** Assert metasploit_run is absent and the six other groups' tools are present. This is the key regression: metasploit (about 518MB) must be opt-in. Tier: pure unit.
- **Explicit list overrides defaults.** `["metasploit"]` returns only `{"metasploit_run"}`. Tier: pure unit.
- **Empty list is not None.** `[]` must return an empty set, not defaults. A caller doing `enabled_tools or None` or `if not enabled_tools` would silently re-enable every default group. Tier: pure unit. This is the most likely real regression.
- **Unknown id ignored.** `["bogus"]` returns an empty set; `["hydra", "bogus"]` returns only hydra's tools. Tier: pure unit.
- **Duplicate ids in the list are harmless.** Tier: pure unit, low priority.

### packages_for_enabled_tools(enabled_tools) (lines 113-126)

- **None excludes metasploit-framework.** Tier: pure unit.
- **Empty list still returns the full baseline.** `packages_for_enabled_tools([]) == list(BASELINE_KALI_PACKAGES)`. Baseline is always installed, and this pins that. Tier: pure unit.
- **Explicit metasploit adds exactly its package.** Tier: pure unit.
- **Branch consistency.** The None branch and the explicit branch duplicate logic. Assert `tool_names_for(None) == tool_names_for([g.id for g in TOOL_GROUPS if g.default_enabled])`, and the same for `packages_for_enabled_tools`. This is a non-tautological check on two code paths that can drift. Tier: pure unit.
- **Order is stable.** Permuting the input list gives the same output, because the function iterates TOOL_GROUPS in declaration order. Matters if the package list feeds an image hash or cache key. Tier: pure unit, low priority.

## Testability blockers

1. **config.py, import-time construction (blocking).** Line 52 runs `settings = Settings()` at import. Six required fields have no defaults, so merely importing `src.core.config` (and therefore anything importing `settings`, including ollama_manager) raises ValidationError unless the environment or a `.env` provides all of them. Workaround for tests: set env vars in a conftest before any import, or lazy-load settings through a factory. Constructing `Settings(_env_file=None, ...)` in tests works only for the class itself, since the module import still runs the singleton.
2. **config.py, `.env` resolution (isolation hazard).** `env_file=".env"` is resolved against the current working directory. A developer's real `.env` with real credentials can leak into tests, and results depend on where pytest is run. Mitigate with `_env_file=None` in fixtures, or `monkeypatch.chdir` to a tmp directory.
3. **ollama_manager.py, module-level singleton (blocking for clean unit tests).** Line 111 instantiates `OllamaManager()` at import, which builds an `AsyncClient` from `settings.ollama_url`. Combined with blocker 1, the module cannot be imported without env. Tests must patch `AsyncClient` before import or reassign `.client` after an import that already happened.
4. **ollama_manager.py, no client injection point.** `__init__` hardcodes `AsyncClient(settings.ollama_url)` with no parameter. Recommended change: `def __init__(self, client=None)` defaulting to the real client. This is a small change and removes the need for patching.
5. **No eager network I/O found.** `AsyncClient` construction is not shown to perform a connection in this file, but the `ollama` package itself was not inspected, so this is an assumption.
6. **tool_groups.py and pipeline_modes.py.** No blockers. They are pure data and functions with no imports beyond the standard library.
7. **Cross-module drift checks** (tool names vs agent_tools.py) need source parsing rather than imports, because importing agent_tools pulls in kali_integration. This is not a hard blocker, but the test design depends on it.
