# Implementation plan — Milestone 3b: Model quantization selection

Spec: none written — this follows [docs/plans/milestone-3-remote-ollama-connection.md](milestone-3-remote-ollama-connection.md)'s
own precedent for a smaller addition "requested directly, not in the written
spec" (that plan's F3), rather than going through a separate
`describe-new-feature` session first. Milestone 3 itself is fully shipped
(E1/O1–O5/F1–F4/T1 all merged per `git log`) — this is a follow-on addition
to the model-catalogue/AISettings surface that milestone built, not a reopening
of its own subtasks. Per CLAUDE.md rule 1 this plan needs user acceptance
before any subtask starts.

## Motivation

Today `backend/models_list.json`'s 30 curated entries are one Ollama tag per
row (e.g. `qwen3:32b`, already Q4_K_M by default, ~20GB). A lower-precision
quantization of the same model (e.g. `qwen2.5:32b-instruct-q2_K`, ~12GB,
confirmed to exist as a real Ollama library tag — see Assumptions) can run on
meaningfully less VRAM at some quality cost. Nothing in the catalogue, the
schema, or the dashboard today represents "the same base model, a different
quantization" — every model reference in the codebase (catalogue JSON,
`ProjectSettings`' six `*_model_name` fields, `ChatOllama(model=...)`,
`aiModelsManager.isInstalled`) treats the Ollama tag as one opaque string, by
design. This plan adds quantization as a first-class, but additive, concept
on top of that — it does not change how a model is stored on a project or
passed to `ChatOllama` at all (a chosen quantized tag is just another valid
tag string, already supported everywhere).

## Decisions made while scoping this (confirmed with the user)

1. **Grouped UI**: quantization variants of the same base model render as
   **one card** in the AISettings grid, with a quantization picker inside
   the card — not one flat card per variant. Chosen over the simpler
   flat-list alternative because the grid would otherwise get a handful of
   near-duplicate cards differing only in a suffix.
2. **Claude researches real tags/sizes via web search**, not invented or
   user-supplied — confirmed per model against Ollama's actual library pages
   before any row is added to `models_list.json`. A wrong "fits on 8GB VRAM"
   claim is the trust failure this whole feature exists to avoid.

## Scope note — one deliberate reversal of a prior constraint

Milestone 3's plan (F3) explicitly said **"`AIBox.vue` is explicitly out of
scope... the user specifically wants its hover-to-expand metadata behavior
kept exactly as it is."** Q5 below necessarily changes `AIBox.vue` to add
the in-card quantization picker — that's a direct consequence of decision 1
above, not scope creep rediscovered mid-implementation. The existing
hover-to-expand metadata behavior is preserved for whichever variant is
currently selected; only the card's content becomes variant-dependent.

## What this explicitly does not do

- **No host VRAM detection.** The backend/dashboard has no mechanism to read
  the user's actual GPU memory, and this plan doesn't add one. Each variant
  still only shows its own disk/VRAM footprint (`size_gb`, already shown
  today) — the user judges fit against their own hardware, same as today's
  single-quant cards already require.
- **No free-text "pull any tag" input.** You can only install a model/variant
  already present in the merged catalogue+installed grid, same as today —
  this plan only adds more curated catalogue rows, not a new pull mechanism.
- **No change to `ProjectSettings`, `ChatOllama` construction, or the F4
  mismatch warning** (`aiModelsManager.isInstalled`) — a chosen quantized tag
  is stored and matched as the exact same opaque string every other model
  name already is.

## Assumptions

- **Not every catalogued model has a published alternate-quantization tag.**
  Confirmed by a spot web search during planning: `qwen2.5:32b` (Q4_K_M,
  ~20GB) and `qwen2.5:32b-instruct-q2_K` (~12GB) both exist as real
  `ollama.com/library` pages; no `q8_0` tag for that model could be found on
  Ollama's own library (only on third-party mirrors, which this plan does not
  use). Q3 below confirms coverage per model rather than assuming every entry
  gets variants — some may end up with none.
- **`base_name` is an explicit new field, not derived from `family` +
  `parameters_size_b`.** Deriving the grouping key from existing numeric
  fields risks an accidental collision (two unrelated entries sharing a
  rounded parameter count) and is less legible in the JSON than naming the
  group directly.
- **Ollama's `show()` response exposes quantization for already-installed
  models** via `details.quantization_level` (to be verified against the
  actually-installed `ollama` package's types in Q2, the same discipline
  M3's O2 used for its exception types — not assumed from memory).

## Subtasks

### Q1 — `base_name`/`quantization` fields on `OllamaModelData`
(depends on nothing — do first)
- **Changes**: `backend/src/schemas/ollama_scheme.py`'s `OllamaModelData`
  gains `base_name: Optional[str] = None` and `quantization: Optional[str] =
  None`. A `model_validator(mode="after")` sets `self.base_name =
  self.base_name or self.name` so every constructed instance always has a
  concrete, non-`None` `base_name` — no consumer anywhere else needs an `??
  name` fallback. None of the 30 existing `models_list.json` rows need
  editing for this subtask (both new fields are optional and absent rows
  simply self-group to their own `name`, exactly matching today's implicit
  one-card-per-row behavior).
- **Test**: `tests/unit/schemas/test_ollama_scheme.py` (new, or extended if
  one already covers `OllamaModelData`/`parse_parameter_size`) — an instance
  built without `base_name` has `base_name == name` afterward; one built with
  an explicit `base_name` keeps it; `quantization` defaults to `None` and
  round-trips through `model_validate_json`/`model_dump_json` unchanged.
- **Difficulty / model**: Easy — Haiku.

### Q2 — Surface installed models' real quantization from Ollama's own metadata
(depends on Q1; independent of Q3/Q4, different files — can run in parallel)
- **Changes**: `backend/src/services/ollama_service.py`'s
  `get_models_list`, right next to its existing `family =
  getattr(details, "family", "")` line, adds `quantization =
  getattr(details, "quantization_level", None)` and passes it into the
  constructed `OllamaModelData` (`base_name` left unset — defaults to `name`
  via Q1's validator; this subtask makes no attempt to infer a canonical
  grouping for a model Ollama alone reports, only catalogue rows get curated
  groupings, per Q3). **Verify `quantization_level` is the real attribute
  name** against the installed `ollama` package's `ShowDetails`/`ListDetails`
  types before writing this, not from memory (same discipline M3's O2 used
  for its exception types) — if the real attribute name differs, use that
  one instead and note the correction here.
- **Test**: extend `tests/unit/services/test_ollama_service.py` — a fake
  `show()` response with `details.quantization_level = "Q4_K_M"` produces an
  `OllamaModelData.quantization == "Q4_K_M"`; a response missing that
  attribute entirely yields `quantization is None`, not a crash (mirrors this
  file's existing `getattr(details, ..., "")` defensive pattern one line
  above).
- **Difficulty / model**: Easy — Haiku. Mechanical, mirrors an existing line
  in the same function.

### Q3 — Curate real quantization-variant catalogue rows
(depends on Q1 only — needs the new fields to exist for the JSON to validate;
independent of Q2/Q4, can run in parallel)
- **Changes**: For each `models_list.json` entry with `parameters_size_b >=
  14` (roughly where a lower quant starts changing which VRAM tier a model
  fits in — currently the 14b/30b/32b-class entries), web-search
  `ollama.com/library/<model>` for that exact model to find which
  quantization tags are actually published there. For each confirmed real
  tag (skip any model with none — do not invent one): add one new row with
  `name` = the real tag, `base_name` = the existing entry's `name`,
  `quantization` = its label (e.g. `"Q2_K"`), the same `family`/`thinking`/
  `context_window`/`parameters_size_b` as the base entry, `recommended: null`,
  and `size_gb` from the real published size on that same page (never
  estimated/computed). Also set `quantization` on the pre-existing
  default-tag row for any model that gains at least one sibling, so the
  group's own base entry is labeled too (exact default-label wording, e.g.
  `"Q4_K_M"` vs `"Q4_K_M (default)"`, decided during this subtask, not
  guessed here).
- **Test**: no behavioral test (this is data) — but add one assertion to
  whatever test already round-trips `models_list.json` through
  `OllamaModelsList.model_validate_json` (or a new small one if none exists):
  every row's `base_name` that isn't equal to its own `name` must match
  another row's `name` in the same file — catches a typo'd grouping key that
  would silently orphan a variant into its own single-card group.
- **Difficulty / model**: Hard — Sonnet, high effort. Not complex code, but
  the research discipline is the entire point — every tag and size must be
  confirmed against Ollama's own library page, never guessed, and a subtly
  wrong claim here directly reproduces the "told the user 8GB is enough and
  it OOMs" failure mode that motivated this feature.

### Q4 — `AISettings.vue`: group variants into one card per base model
(depends on Q1; independent of Q2, can start in parallel; doesn't need Q3's
real data landed first — can be built and tested against synthetic fixture
rows with `base_name` set, then verified against Q3's real rows once they land)
- **Changes**:
  - New computed `groupedModels`, built from the existing `mergedModels`,
    keyed by `base_name`. Each group: `{ base_name, family, recommended (the
    first variant that carries one, if any), variants: MergedModel[] }`,
    variants sorted with the default (`quantization == null` or the
    explicitly-labeled default) first, then descending by `size_gb`.
  - `staticFilters`/`familyFilters` counts switch from counting
    `mergedModels` rows to counting `groupedModels` groups — the sidebar's
    "All models: N" must match the number of cards actually rendered, not the
    number of underlying catalogue+installed rows.
  - `filteredModels` → `filteredGroups`: a group matches the active filter/
    search if **any** of its variants does (e.g. typing "q2_k" surfaces the
    whole group even though only one variant's name contains it).
  - The grid renders one `AIBox` per group, passed a new `variants` prop
    (replacing the single `model` prop — see Q5) instead of one flattened
    `OllamaModelData`.
- **Test**: extend `AISettings.spec.ts` — three synthetic rows sharing one
  `base_name` render exactly one grid card, not three; that card's variants
  prop contains all three, sorted default-first; the "All models" and
  relevant family count reflect **groups**, not rows (the regression this
  subtask is actually protecting — verify by reverting the count source back
  to `mergedModels.value.length` and confirming this goes red); a model with
  no siblings (every one of today's ~25 single-row entries) still renders
  exactly as before — one card, one variant in its `variants` array; a search
  query matching only a non-default variant's name still surfaces the group.
- **Difficulty / model**: Hard — Sonnet.

### Q5 — `AIBox.vue`: in-card quantization picker
(depends on Q4's `variants` prop existing)
- **Changes**: Props change from `model: OllamaModelData` to `variants:
  OllamaModelData[]` (at least one element — Q4 always passes ≥1). New
  internal `selectedVariant` (`ref`, initialized to `variants[0]` — already
  sorted default-first by Q4). When `variants.length > 1`, a small pill/
  segmented row renders one control per variant (label: quantization + size,
  e.g. `"Q2_K · 12.0GB"`), clicking one updates `selectedVariant`. Every
  existing reference to `props.model.*` inside the component (name display,
  the metadata rows, the install/delete action button, the download-queue
  lookup by name, the delete-confirmation dialog) is re-pointed at
  `selectedVariant.value.*` instead — install/delete/select all act on
  whichever variant is currently selected, not always the group's first one.
  The existing hover-to-expand transition and metadata-row markup are
  otherwise untouched, now just driven by `selectedVariant` instead of
  `props.model` directly.
- **Test**: extend/add `AIBox.spec.ts` — a single-variant card (today's
  normal case) renders identically to before this change (regression guard);
  a multi-variant card renders one picker control per variant; clicking a
  different variant updates the displayed name/size and which action
  (install vs. delete) the button shows when that specific variant's
  installed-state differs from the one initially selected; the `select`/
  `deleted`/`download-finished` events fire with the **currently selected**
  variant's data — verify by hardcoding the emit to always use `variants[0]`
  and confirming this goes red once a non-default variant is selected.
- **Difficulty / model**: Hardest — Sonnet, high effort. This is the one
  subtask where "a card shows one model" (every existing assumption in this
  file) becomes "a card shows whichever variant is currently chosen" — give
  the subagent the full list of `props.model.*` read sites in the current
  file verbatim and have it re-check each one against `selectedVariant`,
  rather than a quick find-replace a cheaper pass might only half-apply.

### Q6 — Visual review (rule 5, not delegated)
- Screenshots: a multi-quant group's default (unselected/not-hovered) state;
  hover showing the picker row alongside the expanded metadata; each
  quantization selected in turn, showing its own size and correct
  install/delete action; one quantization installed while a sibling isn't
  (proving the action button tracks the selection, not the group); the
  sidebar's "All models"/family counts before vs. after this change (proving
  groups-not-rows counting); the same grouped card rendered inside
  `ModelPickerDialog.vue` with a project's already-chosen quantized tag
  showing as selected. Published as one Artifact per rule 5, each screenshot
  labelled with its state.

## Sequencing

1. **Q1** first — nothing else can start without it.
2. **Q2** and **Q3** after Q1, in parallel (different files; Q3 is pure data
   curation and doesn't block or get blocked by Q2's code change).
3. **Q4** after Q1 (can start in parallel with Q2/Q3, using synthetic
   fixture rows — doesn't need Q3's real data landed to be built and tested,
   only to be visually reviewed against real variants in Q6).
4. **Q5** after Q4 (needs the `variants` prop to exist).
5. **Q6** last, once Q3 (real data), Q4, and Q5 have all landed.

## Open questions

- **Coverage is whatever Q3's research actually finds** — not every
  14B+ catalogue entry is guaranteed to have an officially published
  alternate-quantization tag on `ollama.com`. This plan does not promise a
  picker on every large model, only on the ones Q3 confirms have a real tag.
- **Default-variant label wording** (plain `"Q4_K_M"` vs. `"Q4_K_M
  (default)"` in the picker) — a small copy decision made during Q5, not
  guessed here.
- **`ollama` package's real attribute name for quantization** on an
  installed model's `show()` response (assumed `details.quantization_level`)
  — confirmed against the actually-installed package in Q2, corrected there
  if wrong.
