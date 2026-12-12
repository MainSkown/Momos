# Crawler report: `backend/src/schemas/*.py`

Scope: all 10 .py files read in full (project_scheme.py, target_scheme.py, vulnerability_scheme.py, agent_log_scheme.py, agent_run_scheme.py, attack_vector_scheme.py, kali_scheme.py, ollama_scheme.py, test_session_scheme.py, __init__.py). No code was executed. Items marked "verify" are inferences from reading the source and should be confirmed by a test run before anyone treats them as bugs.

Likely real bugs surfaced by this review (highest priority):
1. `parse_parameter_size` (ollama_scheme.py) raises ValueError on malformed numeric strings (e.g. "1.2.3B", "."), and silently returns 0.0 for million-scale sizes (e.g. "137M").
2. SQLModel `table=True` classes skip Pydantic validation on construction (verify). If so, `Vulnerability(...)` built directly bypasses the CVSS vector validator and never computes `cvss4_score`.
3. `AttackVector.updated_at` has no `onupdate`, so it only changes if the DB layer sets it manually (verify in database_manager.py).
4. No schema-level bounds or enum checks on `max_concurrent_agents` (accepts 0 or negative), `pipeline_mode`, `AgentRunBase.role`, and `TargetBase.run_mode`.

## vulnerability_scheme.py

### severity_label(score: float) -> str
- Band-edge boundaries: 0.0 -> informational; 0.1 and 3.9 -> low; 4.0 and 6.9 -> medium; 7.0 and 8.9 -> high; 9.0 and 10.0 -> critical. Catches off-by-one edits such as changing `>=` to `>`. Tier: pure unit.
- Negative input (e.g. -0.1) falls through to "informational". The test should pin whether that is intended, since it hides bad input. None input raises TypeError. Tier: pure unit.
- Round-trip: `severity_label(SEVERITY_SCORES[k]) == k` for every key. This is not tautological because SEVERITY_SCORES and `_SEVERITY_BANDS` are two independent tables, so it catches drift between them. Tier: pure unit.
- Sweep 0.0 to 10.0 in 0.1 steps and collect the labels returned; the set must equal SEVERITY_LEVELS. Catches a band label missing from the exported set (consumers filter on SEVERITY_LEVELS). Tier: pure unit.

### VulnerabilityBase.validate_cvss4_vector (field_validator)
- Empty string and whitespace-only input raise ValueError with "cvss4_vector is required.".
- A valid CVSS:4.0 vector is accepted and the returned value equals `CVSS4(v).clean_vector()`. Assert against the library's actual output, not a hand-written string.
- A CVSS:3.1 vector and garbage input are rejected with a ValueError (surfacing as a Pydantic ValidationError), not a leaked CVSS4Error. A v3.1 string accepted here would be scored with the wrong formula.
- A vector with surrounding whitespace: the validator strips only for the emptiness check and passes the raw value to CVSS4. Pin whatever the actual behavior is. Tier: pure unit, but use VulnerabilityBase or ResponseVulnerability, not the table class (see blockers).

### VulnerabilityBase.compute_cvss4_score (model_validator, mode="after")
- A caller-supplied `cvss4_score` (e.g. 9.9 on a vector that scores 5.x) is overwritten by the computed base score. Catches stored score drifting from the vector.
- Reference values: pin 2-3 vectors against the public CVSS v4.0 calculator. The all-N vector should give 0.0 and the all-High network vector (AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N) should give 9.3. Confirm these numbers against the calculator before pinning them. Tier: pure unit.

### Vulnerability (table=True): construction path
- `Vulnerability(name=..., cvss4_vector="not a vector", proof_of_concept="x", ...)` should raise, and `Vulnerability(... valid vector ...)` should have a computed `cvss4_score` equal to the reference. Expected to FAIL if the table-model validation bypass holds (verify). If it does, every finding built directly skips the only guard. Tier: pure unit (no DB needed to construct).

### ResponseVulnerability.severity (computed_field)
- Returns `severity_label(cvss4_score)`. Test at a boundary (8.9 -> "high") and confirm `severity` appears in `model_dump(mode="json")` and in the JSON schema. Tier: pure unit.
- Input-ignored: passing `"severity": "low"` alongside a critical-scoring vector must still yield "critical". Guards against someone re-adding the removed independent field. Tier: pure unit.
- `from_attributes` path: validating from an object whose stored `cvss4_score` disagrees with its vector should recompute the score from the vector. Use a plain object or SimpleNamespace. Tier: pure unit.

## target_scheme.py

### ValidPort / TargetBase.ports
- Range 1..65535 enforced: 0 and 65536 rejected; 1, 65535 and None accepted, via `ResponseTarget`/`TargetBase` (pydantic-validated). Tier: pure unit.
- None is preserved through a `ResponseTarget` round-trip and not coerced to `[]`. project_scheme's comments state None means "all ports" and `[]` means "none". Coercion would blur those two. Tier: pure unit.
- Note: `Target` (table=True) does not enforce this range (see blockers).

### TargetBase.run_mode / safety_cap_duration
- `run_mode` is an unvalidated str. An invalid value should be rejected at the API boundary. Tier: mocked dependency (router).
- `safety_cap_duration` is documented as meaningful only for "until_vectors_checked", with no cross-field validator. Low priority: test whichever rule the service expects. Tier: mocked dependency.

### AgentTargetScope (TypedDict)
- Its keys (name, ipv4, ipv6, description, ports) must match the placeholders used by the prompt renderer. See the project_scheme prompt section. Tier: mocked dependency.

## project_scheme.py

### project_settings_factory(project_id)
- Echoes `project_id`; sets `pipeline_mode == "multi_agent"` explicitly, which differs from the class default "single_agent". Catches removal of the override, which would silently put new projects on the legacy pipeline. Tier: pure unit.
- `enabled_tools is None` (not `[]`). Catches a change to `[]`, which would mean "no tools" for every new project. Tier: pure unit.
- `starting_prompt == base_starting_prompt`; each of the four per-role prompts equals its module constant and is non-empty; the single-agent `starting_prompt` is not copied into the per-role fields (comment says never migrated). Tier: pure unit.
- Defaults with documented intent: `allow_shell` and `allow_install_packages` True, `max_concurrent_agents == 1`, `max_context_window is None`, model names `""` not None. Pick only the ones with documented intent; do not restate every field. Tier: pure unit.

### ProjectSettingsBase defaults (class-level)
- `ProjectSettings` constructed without `pipeline_mode` yields "single_agent". This is the migration default for existing rows that the comment relies on. Borderline, but the comment makes it a contract. Tier: pure unit.
- `pipeline_mode` is an unvalidated str, and its valid literal set is duplicated from src.core.pipeline_modes. Test that the accepted set equals that module's valid values (drift guard). Importing src.core.pipeline_modes may trigger the cycle the comment warns about, so verify import order first. Tier: pure unit if the import is cycle-safe, otherwise mocked dependency.
- `max_concurrent_agents` has no lower bound. Test that the API rejects values below 1. Tier: mocked dependency (router).
- `allow_install_packages` is documented as effective only when `allow_shell` is also true. The schema has no validator. Test the effective value at the router or service layer. Tier: mocked dependency.

### Prompt templates (base_starting_prompt, orchestrator/scouting/pentesting/reporting_starting_prompt)
- Placeholder contract: base, orchestrator and scouting use {{name}}, {{description}}, {{ipv4}}, {{ipv6}}, {{ports}}; pentesting also uses {{attack_vector}}; reporting has none. Test that the renderer fully substitutes each template from a populated AgentTargetScope and leaves no "{{" behind. A typo would otherwise send a literal placeholder to the LLM. Tier: mocked dependency (renderer).
- Renderer with ports=None: output should be an explicit, deliberate value, not the string "None" or "[]". Tier: mocked dependency.
- Tool-name contract: each role's prompt must name only tools that role actually has. The orchestrator prompt says it has exactly run_scouting, dispatch_pentest_batch and request_report, so assert set equality with the orchestrator's real tool list. Check identifiers, not prose wording, to avoid brittle tests. Tier: mocked dependency (tool registry).
- Reporting prompt says the transcript is "shown below". Test that the reporting message builder appends the run transcript. Tier: mocked dependency.

## agent_run_scheme.py

### AGENT_RUN_ROLES and AgentRunBase.role default
- The default "single_agent" is a member of AGENT_RUN_ROLES, and the tuple equals exactly the five role names. Catches rename drift, since the default is a literal and not a reference to the tuple. Tier: pure unit.
- `role` is unvalidated. An invalid role should be rejected at ingestion (run_registry / persistence). Tier: mocked dependency.

### AgentRun partial unique index (agentrun_single_agent_per_target)
- Inspect `AgentRun.__table__`: the index exists, is unique, covers `target_id`, and its postgresql_where compiles to `role = 'single_agent'`. Losing unique or changing the predicate would allow duplicate single-agent rows and break upsert_agent_run. Tier: pure unit (metadata inspection). A behavioral test needs Postgres (integration).

## attack_vector_scheme.py

### AttackVector.updated_at
- Declared with `default_factory` only and no `onupdate`, so the column does not advance on UPDATE at the schema level. Test: after a status change through the DB layer, `updated_at` moves forward. If database_manager does not set it manually, this is a bug (verify). Tier: mocked dependency or integration (Postgres).

### Status transitions
- No transition validation in the schema: PENDING -> TESTED_VULNERABLE is accepted. Rules such as "only one TESTING vector per target" and "report requires a selected vector" belong in the service layer. Tier: mocked dependency (service), not this file.

### AttackVectorBase.status default PENDING
- Low value on its own. Fold into a broader defaults test if one exists. Not worth a standalone test.

## agent_log_scheme.py

### AgentLogBase.raw_output
- The comment says raw output is never resent to the model (LangChain ToolMessage artifact). This is not enforceable in the schema. Test at the tool-message construction layer that the artifact is not included in model-facing content. Tier: mocked dependency (agent_tools).

### AgentLogType / AgentLogBase
- No validators or logic. The session_id FK is covered by the metadata-resolution test in the cross-cutting section. Nothing else worth testing here.

## test_session_scheme.py

### TestSessionResponse / TestSessionDetailResponse: internal field not exposed
- `last_resumed_at` must not appear in `TestSessionResponse.model_fields`. The comment says it is never exposed over the API, and this guards against an accidental leak. Detail response fields equal the Response fields plus `vector_counts` and `vulnerability_count`. Tier: pure unit. Low to medium priority.

### TestSession timing semantics (active_seconds, last_resumed_at)
- The schema has no logic. The accumulation and pause/resume/abort arithmetic lives in agent_service._finalize_session and mark_orphaned_sessions_aborted. Those tests belong in the service suite (mocked dependency), not here.

### Persisted enum values
- TestSessionOutcome, AgentRunState, AttackVectorStatus, AgentLogType and KaliCreationStage values are stored as strings. Pin the exact value strings, since renaming one breaks existing rows. Low priority. Tier: pure unit.

## kali_scheme.py

### KaliCreationStage.__str__
- `str(stage)` and `f"{stage}"` return the bare value (e.g. "installing_packages"), not "KaliCreationStage.installing_packages". The websocket payload depends on this, and str-mixin enum formatting has changed across Python versions. Tier: pure unit.
- Optional: if the dashboard derives progress from enum order, pin that the member order matches the creation sequence (checking, starting, updating, installing, creating_user, verifying). Verify the dashboard first. Tier: pure unit.

### KaliStatusResponse invariants
- No validator. Invariants such as "stage is None unless building" and "target_id set when active" are not enforced. Test at the producer (KaliRegistry / kali service). Tier: mocked dependency. Consider a model_validator only if the producer test shows the invariant is actually violated.

## ollama_scheme.py

### parse_parameter_size(param_str)
- Basic cases: "7B" -> 7.0; "7.6B" -> 7.6; "7b" -> 7.0 (IGNORECASE); "70 B" -> 70.0; None and "" -> 0.0; no match such as "Unknown" -> 0.0. Tier: pure unit.
- Malformed numerics: "1.2.3B", ".", "..B" raise ValueError from float() today. Expected to FAIL, and it is a real bug because one bad Ollama name can break model listing. Tier: pure unit.
- Million-scale sizes: "137M" returns 0.0 silently, so a 137M model is labeled 0 B. The test should pin an explicit behavior (convert to 0.137, or raise). Tier: pure unit.
- MoE naming: "8x7B" returns 7.0 because the regex finds "7B" and ignores the "8x" prefix. Pin the expected behavior. Low likelihood, since Ollama usually reports total parameters. Tier: pure unit.
- Unanchored regex: "qwen2.5-7B-instruct" -> 7.0, confirming the version digits are not picked up. Tier: pure unit.
- Caller mapping of details.parameter_size into `OllamaModelData.parameters_size_b` lives in the Ollama service. Tier: mocked dependency.

### export_json_schema(output_path)
- Writes valid JSON whose schema matches OllamaModelsList. Pass `tmp_path`, because the default `models.schema.json` is relative to the CWD. Low priority, dev utility. Tier: pure unit.

### OllamaModelData / OllamaModelsList / OllamaQueueDetails / OllamaDownloadProgress
- Declarative only. No tests recommended.

## __init__.py and cross-cutting checks across table models

- `configure_mappers()` succeeds after importing src.schemas. Catches `back_populates` and relationship typos without needing a DB. Tier: pure unit.
- Every datetime column in `SQLModel.metadata.tables` is `DateTime(timezone=True)`. The comments in five files warn about naive timestamps, and this one parametrized test covers all of them. Highest-value single test in this package. Tier: pure unit.
- Every `default_factory` datetime returns a tz-aware UTC value (parametrize over Project-related table classes: AgentLog, AgentRun, AttackVector, Vulnerability, TestSession). Tier: pure unit.
- Every ForeignKey string (e.g. "testsession.id", "agentrun.id", "vulnerability.id", "project.id", "target.id") resolves to an existing table column. Catches typos that only fail at create_all time on Postgres. Tier: pure unit.
- Every name in `__all__` resolves, and `from src.schemas import *` succeeds. A stale entry raises AttributeError on star-import. Tier: pure unit.
- A fresh interpreter can import src.schemas. The modules rely on top-level `from . import Target`, which only works because __init__ binds Target before importing them. Tier: pure unit (subprocess).

## Not worth testing (declarative boilerplate)
- Plain SQLModel field declarations, Base/Response pairs, `from_attributes` configs.
- KaliUser, ConsoleSessionInfo (Literal declaration), OllamaModelName, ProjectRequest, ProjectSettingsBody.
- DEFAULT_LOG_PAGE_SIZE (a constant).
- Wording of the prompt prose. Test the placeholder and tool-name contracts only.

## Testability blockers
1. Postgres-only column types: `ARRAY(String)` on ProjectSettings.enabled_tools, `ARRAY(Integer)` on Target.ports, and a `postgresql_where` partial index on AgentRun. These cannot be created on SQLite, so DB-backed tests need Postgres (integration tier). Metadata inspection still works in pure unit tests.
2. SQLModel `table=True` classes do not run Pydantic validation on construction. `ValidPort`, `validate_cvss4_vector` and `compute_cvss4_score` apply only to the non-table Base and Response classes. Tests must target those classes or go through `model_validate`. This is also the likely real bug in item 2 of the priority list above (verify first).
3. Fragile import order: vulnerability_scheme, agent_log_scheme, agent_run_scheme, attack_vector_scheme and test_session_scheme all do top-level `from . import Target`. This works only because `__init__.py` imports target_scheme first. Reordering `__init__.py` breaks the package with ImportError. Not a blocker for tests, but worth a cross-cutting import test.
4. Prompt rendering and the tool-name contract live outside this package. Prompt tests need the renderer and the tool registry, which may pull in heavy imports (LangChain, DB). Stub or mock those imports.
5. The pipeline_mode literal is duplicated from src.core.pipeline_modes, and the comment warns about an import cycle through src.core/__init__. A drift test must either import in a specific order or mock that module.
6. `export_json_schema` defaults to a CWD-relative path. Always pass `tmp_path` in tests.
7. Star-imports (`project_scheme`, `kali_scheme`, `ollama_scheme`) leak names into the package namespace, and `__all__` omits several public names: ProjectRequest, ProjectSettings, ProjectSettingsBase, ProjectSettingsBody, KaliUser, ConsoleSessionInfo, KaliCreationStage, KaliStatusResponse, OllamaModelData, OllamaModelsList, parse_parameter_size, export_json_schema. Direct imports still work, but `from src.schemas import *` will not provide them. Check whether any consumer relies on star-import. Not a blocker for direct imports.
