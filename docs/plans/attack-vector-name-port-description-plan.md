# Implementation Plan — Attack vectors with Name, Port and Description

Spec: none written, requested directly. Per CLAUDE.md rule 1 nothing is implemented until this plan is accepted. Per the pacing preference, implementation stops after each part (Backend, Frontend, Docs) and waits.

## Motivation

A vector today is one free-text `description`. The board shows that whole string, so a card is as long as whatever the agent wrote. Two things are wanted:

1. **Structured fields**: `name`, `port`, `description`. The card shows only the name. Hovering shows everything in a tooltip-style box.
2. **Better hand-off between agents**: the description should carry what the proposing agent already learned (the command it ran, the key output, versions, what to test), so the pentesting agent assigned to the vector does not repeat the enumeration.

## What the code already gives us (verified by reading it)

- `description` is the only content field. It lives in `AttackVectorBase` and `FootholdAttackVectorBase` and is rendered in 7 places: `orchestrator_agent.py` (board, twice), `agent.py` (single-agent board), `single_agent_vector_tools.py`, `scouting_tools.py`, `foothold_scouting_tools.py`, and the pentesting agents' "assigned vector" context. `orchestrator_tools.py` passes `vector.description` (a bare string) into `PentestingAgent`/`FootholdPentestingAgent` and into the `{{attack_vector}}` / `{{foothold_attack_vector}}` prompt placeholders.
- **Three** near-identical `propose_*` tools (scouting, single agent, foothold scouting) each re-implement strip, dedup, save, broadcast and format. That is the rule-4 trigger to extract the shared parts now, since all three must change the same way.
- Pentesting's `report_outcome(new_vectors: List[str])` and the foothold equivalent also create vectors from plain strings.
- Scouting dedups by exact description string (`_proposed_vector_history`, persisted in the checkpoint as `proposed_vectors: List[str]`).
- DB migrations are hand-written idempotent `ALTER TABLE ... IF NOT EXISTS` in `DatabaseManager` (no Alembic).
- The websocket `AttackVectorUpdate` carries `ResponseAttackVector`, so new fields reach the dashboard with no websocket change.
- `AttackVectors.vector-card` markup is duplicated in `Footholds.vue`. `reusable/Tooltip.vue` exists but takes a plain `message: string`, centered, max 280px. It cannot show a structured, multi-line body.
- Starting prompts are copied into each project's settings in the DB, so existing projects keep their old prompt text. The tool docstrings (sent to the model by `bind_tools`) are therefore where the new field rules must live; prompt edits only help new projects.

## Design

**Data model** (one shared base, so both vector tables stay in sync):
- `VectorContentBase(SQLModel)`: `name: str` (1–80 chars, stripped), `port: Optional[int]` (1–65535; `None` for vectors not tied to a port, e.g. credential reuse), `description: str` (1–2000 chars).
- `AttackVectorBase` and `FootholdAttackVectorBase` inherit it. `Response*` classes inherit it too, so the API and websocket gain the fields automatically.
- Out-of-range values are **rejected with a message the model can act on**, never silently truncated (the agent would not know its evidence was cut).

**Agent input**: a `VectorProposal` Pydantic model (`name`, `port`, `description`). `propose_attack_vector`, `propose_foothold_vector` and `report_outcome`'s `new_vectors` take `List[VectorProposal]` instead of `List[str]`. The parameter is strictly typed, so the model sees each field's description in the tool schema and an invalid item (blank name, port out of range, description too long) is rejected by validation with a readable error the model can retry from. One invalid item therefore rejects the whole call (amendment 1 below). Shared helper module `vector_proposals.py` owns: the dedup key `(name.casefold(), port)`, in-batch dedup, the `name (port N)` label, and the "Recorded N / Skipped M duplicates" result text. Persistence stays in each tool (different tables).

**Hand-off**: the tool docstrings tell the agent to put in `description`: what was run, the key output lines (trimmed), version/banner evidence, and what exactly to test next. A single `render_vector_brief(vector)` function formats `name / port / description` for any agent that receives a vector, replacing the bare `vector.description` string everywhere, so the assigned pentester sees the full evidence. Orchestrator and single-agent boards (rendered every turn) show `id: name (port N) — first 200 chars of description…` to keep per-turn context small. The full text arrives when a vector is dispatched/started.

**Migration**: `ALTER TABLE attackvector/footholdattackvector ADD COLUMN IF NOT EXISTS name TEXT, port INTEGER`, then `UPDATE ... SET name = left(description, 80) WHERE name IS NULL`. Existing rows keep their description and get a name derived from it. Port stays null.

**Dashboard**:
- `Tooltip.vue` gets an optional `content` slot (keeps `message` as the default, so every current use is unchanged), a left-aligned/pre-wrap option for structured bodies, and flips below the trigger when there is no room above.
- New shared `VectorCard.vue` (name, reported icon, tooltip with Name / Port / Description). `AttackVectors.vue` and `Footholds.vue` both use it, removing the duplicated card markup. History's reuse of `AttackVectors` gets it for free.
- The card still shows only the name. Port is not shown on the card.

## Subtasks

Each backend/dashboard test is written first and seen failing (rule 2).

### Backend

| # | Change | Test (written first) | Difficulty / model |
|---|---|---|---|
| B1 | `VectorContentBase` + `VectorProposal` in `attack_vector_scheme.py`; both vector bases and responses inherit it | Unit (extends `test_attack_vector_scheme.py`, `test_foothold_scheme.py`): blank name rejected, name >80 rejected, port 0/65536 rejected, port `None` ok, description >2000 rejected, whitespace stripped | Easy — Haiku |
| B2 | DB migration + backfill for both tables | Integration (testcontainers, extends `test_database_manager.py`): create the old-shape table with rows, run the migration, assert `name` = first 80 chars of description, `port` null, and running it twice changes nothing | Hardest — Sonnet, high effort (data migration; explicit steps: write the old-shape fixture first, then the SQL) |
| B3 | `vector_proposals.py`: dedup key, in-batch dedup, `name (port N)` label, result-text formatter | Unit: table of inputs. Same name + different port is distinct, same name + same port is a duplicate, name compared case-insensitively, duplicates inside one batch collapse to the first, label omits the port when it is `None`, result text lists recorded and skipped items | Hard — Sonnet |
| B4 | `scouting_tools.propose_attack_vector` takes `List[VectorProposal]`; `ScoutingAgent` dedup by key; `proposed_vectors` checkpoint entries become `"name (port N)"` labels | Unit (extends `test_scouting_tools.py`, `test_scouting_agent.py`): saves name/port/description; duplicate key skipped and not broadcast; a checkpoint written by the old format still loads | Hard — Sonnet |
| B5 | `single_agent_vector_tools`: `propose_attack_vector` and `report_outcome(new_vectors)` | Unit (extends `test_single_agent_vector_tools.py`): same assertions as B4 | Easy — Haiku (copies B4) |
| B6 | `foothold_scouting_tools.propose_foothold_vector` | Unit (extends `test_foothold_scouting_tools.py`) | Easy — Haiku (copies B4) |
| B7 | `pentesting_tools.report_outcome` and the foothold equivalent: `new_vectors: List[VectorProposal]` | Unit (extends `test_pentesting_tools.py`, `test_foothold_pentesting_tools.py`): new vectors saved with all three fields; a call with an invalid new vector is rejected by validation before anything is written (outcome not recorded, no partial vectors), so the retry is clean | Hard — Sonnet |
| B8 | `render_vector_brief()` and `render_vector_board_line()` (truncated); replace every `vector.description` render site and the `{{attack_vector}}` / `{{foothold_attack_vector}}` placeholders; pass the vector object (not a bare string) into the pentesting agents | Unit: brief contains name, port line only when set, full description. Board line truncates at 200 chars and ends with `…`. Assigned-vector context (extends `test_pentesting_agent.py`) and orchestrator board (extends `test_orchestrator_agent.py`) use them | Hard — Sonnet (7 call sites, existing tests must stay green) |
| B9 | Tool docstrings and the five default starting prompts in `project_scheme.py`: field meaning and the "put the evidence in description" rule | Unit: docstring of each propose tool mentions all three field names (cheap guard against the rule vanishing); the prompts are text and are checked by review | Easy — Haiku |
| B10 | Fix the existing tests that construct `AttackVector(description=...)` / `FootholdAttackVector(...)` so they pass a `name` (about 15 files; mechanical) | The existing suite itself; `pytest` must be green | Easy — Haiku |
| B11 | Regenerate the dashboard API client (`yarn api:sync`) | n/a (generated) | Easy — Haiku |

### Dashboard

| # | Change | Test (written first) | Difficulty / model |
|---|---|---|---|
| F1 | `Tooltip.vue`: `content` slot, left-aligned option, flip below when there is no room above | `@vue/test-utils`: hover shows the slot content; without the slot `message` renders exactly as before; flip when the trigger rect is near the viewport top (mock `getBoundingClientRect`) | Hard — Sonnet |
| F2 | `VectorCard.vue` (name, reported icon, tooltip content, click emit); use it in `AttackVectors.vue` and `Footholds.vue`; `en.ts` strings for "Port" / "Description" | Component test: card text is the name only; hover shows name, port and description; the port row is absent when `port` is null; click still emits `select-vector` in data-driven mode | Easy — Haiku (the pattern is decided above) |
| F3 | Store/types: confirm `momos_store` needs no change (it passes `ResponseAttackVector` through); extend any fixture/type that builds one | `yarn test` + `yarn type-check` green | Easy — Haiku |
| F4 | **Visual review (rule 5)**: screenshots, one Artifact for the Overview vector board | n/a | Me, not delegated |

### Docs

| # | Change | Difficulty / model |
|---|---|---|
| D1 | `docs/architecture.md`, `docs/user_guide.md`, `CHANGELOG.md`: describe the three fields and the hover card | Easy — Haiku |

## Visual review plan (F4)

Screenshots, each labelled with its state, before and after for the changed board:
Overview board default (names only) · hover on a vector with a short description · hover with a 2000-char description (checks the tooltip fits) · hover with no port · hover on a card at the top edge of the viewport and at the left and right edges (flip and clamp) · narrow window · empty board · a very long name · Footholds sub-board · History → Attack Vectors tab. Layout bugs get fixed before the Artifact is published.

## Open questions and assumptions (please confirm or correct)

1. **Port is a single optional integer.** Vectors with no port (credential reuse, a local privilege-escalation path) leave it empty. Protocol (tcp/udp) is not a field; the agent writes it in the description. Say so if you want a list of ports or a protocol field.
2. **Foothold vectors are included**, so both boards behave the same. If you want footholds left alone, B6, the foothold half of B7 and the foothold migration drop out. They are not entangled with the rest.
3. **Boards show a truncated description (200 chars) in agent context.** Without this, long evidence in descriptions would be re-sent to the orchestrator on every turn, and local models have small context windows. The pentester gets the full text. The cap is a constant, easy to change.
4. **Limits**: name 80, description 2000, enforced by rejecting with an explanatory message. The 2000 also bounds the tooltip height.
5. **Dedup changes meaning**: from "identical description text" to "same name and port". Same name on a different port is distinct. A re-proposal with the same name and port but richer evidence is skipped as a duplicate, so that new evidence is lost. I accept this for now because merging into the existing row adds update logic and a race. Tell me if you want an update-on-duplicate instead.
6. **Existing projects keep their saved prompts.** I do not rewrite them. The new rules live in the tool docstrings, which the model always sees. New projects also get the updated prompt text.
7. **Small local models and nested tool arguments.** `List[VectorProposal]` is a list of objects, harder for a weak model than `List[str]`. Mitigation: strict typing puts the field descriptions in the tool schema, and validation errors name the exact item and field so the model can retry in the same run. If testing on the models you use shows frequent failures, the fallback is flat arguments for single proposals. I would raise it with you rather than change course quietly.
8. **No separate "evidence" field.** You asked for exactly three fields, so command results go in the description by convention, enforced only by the docstring and prompt wording. Whether agents actually follow it can only be judged on real runs.

## Plan amendments

1. **Strict typing, whole-call rejection (approved).** Found while briefing B3. The original plan had one invalid item not discard the valid ones, which needs a loosely typed argument that hides the field descriptions from the model's tool schema. You chose strict `List[VectorProposal]`: one invalid item rejects the whole call with a readable validation error and the model retries. This changes B3 and B7 (edited above). For `report_outcome` it means the outcome is not recorded until the retry succeeds.
