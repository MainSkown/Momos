# Architecture

Momos is a self-hosted platform for AI-assisted penetration testing. It
coordinates several large-language-model-driven agent roles that enumerate
and test real targets inside a disposable Kali Linux container, with
every action gated by an explicit, operator-declared scope and
authorization step. Models run through Ollama (local or remote); nothing
about the agent logic depends on a specific hosted LLM provider. A
project is confined to a target scope the operator declares up front, and
every agent action is logged, so what the agents actually did against a
target is always reconstructable from the database rather than trusted
on faith.

This document describes how the backend (`backend/src/`) actually works
today, grounded in the real modules, not an idealized design. Where a
piece of commonly-expected functionality (such as PDF report generation)
is planned but not yet implemented, that is called out explicitly.

## Agent roles and their handoffs

A project's "multi-agent" pipeline is built from six LangGraph agent
roles, each its own class under
`backend/src/core/agent/roles/agents/`: `OrchestratorAgent`,
`ScoutingAgent`, `PentestingAgent`, `ReportingAgent`,
`FootholdScoutingAgent`, and `FootholdPentestingAgent`. Each role is a
genuinely separate LangGraph `StateGraph` with its own state shape and
its own tool allowlist (defined in
`backend/src/core/agent/agent_tools/roles/`) rather than one agent
reused with different parameters - the codebase treats "each role is
its own file/class" as a deliberate structural decision, so a role's
state and tools can't accidentally leak into another's.

The **orchestrator** is the outer loop. It never touches the target
directly - it has no shell, scanning, or session tool at all - and
instead spawns and awaits sub-agents through a small set of its own
tools (`backend/src/core/agent/agent_tools/roles/orchestrator_tools.py`):

- `run_scouting()` spawns a `ScoutingAgent` sub-run against the target.
  Scouting enumerates the target thoroughly and calls
  `propose_attack_vector` for every concrete candidate worth testing
  (e.g. name "vsftpd 2.3.4 backdoor", port 21, with a description of the
  evidence and the next test), recorded as `AttackVector` rows with
  status `pending`.
- `dispatch_pentest_batch(vector_ids, tool_groups=None)` spawns one
  `PentestingAgent` sub-run per given vector id, running them
  concurrently (bounded by the project's `max_concurrent_agents`), and
  blocks until every one of them has finished and reported an outcome.
- `request_report(vector_id)` spawns a `ReportingAgent` sub-run for one
  vector whose status is `tested_vulnerable`, producing a `Vulnerability`
  record.
- `request_tool_access(vector_id, tool_group, reason)` is the
  human-approval gate for letting one specific vector exceed the
  project's own tool ceiling (see "Tool-groups and tool access" below).

When a project has foothold pentesting enabled, the orchestrator has
three mirror-image tools - `run_foothold_scouting`,
`dispatch_foothold_pentest_batch`, `request_foothold_report` - operating
on `Foothold`/`FootholdAttackVector` rows instead of
`Target`/`AttackVector` ones.

The orchestrator has no dedicated "finish" tool of its own; unlike every
other role, its own `_is_done()` is a live condition over the current
`AttackVector` board: scouting has run at least once, nothing is left
`pending` or `testing`, every `tested_vulnerable` vector has already been
reported, and (if foothold pentesting is enabled) every reachable
foothold has been scouted with nothing left pending/testing/unreported
on its own local vector board either.

Each sub-agent role has one job:

- **Scouting** (`ScoutingAgent`) enumerates the target and proposes
  attack vectors. It never exploits anything itself and has no
  `report_vulnerability`/`log_attack_attempt` tool.
- **Pentesting** (`PentestingAgent`) is handed exactly one assigned
  attack vector (its name, port and description) and tests only that
  vector, then calls `report_outcome("vulnerable" | "not_vulnerable" |
  "inconclusive", summary, new_vectors=[{name, port, description}, ...])`
  exactly once. `report_outcome` is refused until the
  agent has made at least one real tool call against the target
  (`_require_tested`), and a `"vulnerable"` claim is further checked
  against the run's own raw tool output
  (`_verify_claim_against_evidence`) before it's accepted. Anything else
  noticed along the way goes into `new_vectors`, each becoming a fresh
  `pending` `AttackVector` for the orchestrator to consider later - the
  pentesting agent never chases a side-finding itself.
- **Reporting** (`ReportingAgent`) never touches the target at all (no
  target scope, no Kali session, nothing in its writer-tool set). It is
  handed the complete, already-persisted `AgentLog` transcript of the
  pentesting run that found the vulnerability (resolved via
  `AttackVector.assigned_run_id`, read fresh from the database - never a
  hand-carried summary) and writes exactly one `report_vulnerability`
  call built only from that real transcript, including a CVSS v4.0
  vector.
- **Foothold scouting** (`FootholdScoutingAgent`) and **foothold
  pentesting** (`FootholdPentestingAgent`) are the same split applied to
  an already-compromised host reached through a previously-opened
  `Foothold` session instead of the target directly - see "The
  foothold-session model" below.

Every sub-agent's own real progress (tool calls, tool results, and any
interrupt it raises) is persisted and streamed back to the orchestrator's
caller as it happens, via the shared draining loop in
`orchestrator_tools._drain_sub_agent`, which also surfaces each
sub-agent's own human-approval interrupts (e.g. `request_port_access`,
`request_tool_access`) through the same websocket/approval mechanism
used elsewhere in the app, keyed by that sub-run's own `agent_run_id`.

Report generation beyond a `Vulnerability` database record - e.g.
rendering a polished PDF write-up - is **planned, not yet implemented**
(tracked for a later milestone).

## Kali-container sandboxing

Each project gets its own disposable Kali Linux container
(`kalilinux/kali-rolling:latest`, named
`momos-kali-worker-<project_id>`), managed by `KaliManger`
(`backend/src/core/kali_integration/kali_manager.py`) and built lazily on
first use by `KaliRegistry.get_manager()`
(`backend/src/core/kali_integration/kali_registry.py`), which de-duplicates
concurrent build requests for the same project behind one in-flight
`asyncio.Future` so only one container is ever built per project at a
time. The package set installed into the container is derived from the
project's `enabled_tools` setting (`tool_groups.packages_for_enabled_tools`)
plus a fixed baseline (`nmap`, `sqlmap`, `hydra`, `nikto`, `whatweb`,
`exploitdb`, ...); a container already running keeps whatever packages it
was built with even if `enabled_tools` changes later.

Inside the container, agent commands run as an unprivileged `momos`
system user, never as `root` - only `nmap`'s own binary is granted the
raw-socket capability it needs (`setcap cap_net_raw,cap_net_admin+eip`)
via `libcap2-bin`, rather than running agent commands as root, because
the firewall rules below are keyed specifically to the `momos` user's
traffic. Before a run starts, `KaliManger.prepare_nftables(target)` tears
down and rebuilds an `nft` ruleset scoped to that one target: the
container's `OUTPUT` chain defaults to `drop`, with explicit `accept`
rules added only for the target's own IP (and its declared port range,
if any), DNS resolution, and an FTP connection-tracking helper (so
passive-mode FTP data connections aren't dropped by the allowlist). Any
other outbound `momos` traffic is dropped. This is rebuilt fresh on every
agent start regardless of whether the container was just built or reused,
so stale rules from a previous target can never persist.

Terminal access is modeled as **persistent interactive sessions**, not
one-shot `docker exec` calls. `KaliManger` tracks real PTY-backed Docker
exec sessions (`KaliSession`, in `kali_session.py`) keyed by
`(target_id, agent_run_id, name)` - every target has a "current" session
(a default bash shell, opened automatically before an agent's first
turn) that `run()`/`interrupt_session()` act on, plus any additional
named sessions an agent opens and switches between (e.g. a dedicated
`ftp` session). Sessions are namespaced per owning agent run, so two
concurrently-running sub-agents on the same target (e.g. two
`PentestingAgent` runs from one `dispatch_pentest_batch` batch) each get
their own independent "current session" pointer and can never see or
interfere with each other's. A per-target cap (`MAX_SESSIONS_PER_TARGET`
= 5) and an idle-timeout sweep (`SESSION_IDLE_TIMEOUT_SECONDS`) bound how
many sessions can accumulate and how long an abandoned one survives. The
same session model backs the human-operated "User Console" (`kali_user.py`
/ `KaliUser`), which opens its own sessions under a fixed sentinel
`CONSOLE_TARGET_ID` rather than a real target, so an agent run's cleanup
can never accidentally tear down a human's open console tab.

When a sub-agent's run ends (normally, on error, or on interrupt), the
tool that spawned it closes only *that* sub-run's own sessions
(`close_sessions_for_run`) - never every session on the target - so a
sibling sub-agent still running concurrently on the same target is left
untouched. The container itself is disposable per project, not
per-run: it persists across runs (so repeated agent runs on the same
project don't pay the full package-install cost again) and is only
actually torn down via `KaliRegistry.delete_manager`/`shutdown`.

## The attack-vector lifecycle

An `AttackVector` (`backend/src/schemas/attack_vector_scheme.py`) is the
unit the whole pentesting pipeline revolves around. Its `status` moves
through a small state machine:

- **`pending`** - proposed by scouting (`propose_attack_vector`) or by a
  pentesting agent's own `report_outcome(new_vectors=...)`, not yet
  assigned to a run.
- **`testing`** - the orchestrator has dispatched it; `assigned_run_id`
  points at the live (or, if the pipeline was paused/interrupted
  mid-batch, abandoned) pentesting sub-run. A vector still sitting at
  `testing` when a fresh dispatch decision is made is treated the same
  as `pending` by `dispatch_pentest_batch` - since the tool always fully
  awaits its whole batch before returning, a lingering `testing` row can
  only mean an earlier run was abandoned, never one still genuinely live.
- **`tested_vulnerable`** / **`tested_not_vulnerable`** / **`inconclusive`**
  - terminal states set by the assigned pentesting agent's own
  `report_outcome` call. `inconclusive` also covers a vector nothing
  could test at all (e.g. missing tool access), rather than a separate
  "skipped" bucket.

Once a vector is `tested_vulnerable`, the orchestrator's
`request_report` spawns the reporting role against it; a successful
report sets `linked_vulnerability_id`, after which the vector shows as
`[reported]` on the orchestrator's own live board and no longer blocks
completion. A lead agent (scouting, or a pentesting agent mid-run via
`new_vectors`) can propose fresh follow-up vectors at any point, so the
board can keep growing over the course of a run, not just at the start.
Every vector is also scoped to the `TestSession` it was created in
(`session_id`), so a fresh run doesn't see a previous session's leftover
vectors.

A vector has three fields, defined once in `VectorContentBase`
(`backend/src/schemas/attack_vector_scheme.py`) and shared by `AttackVector`
and `FootholdAttackVector`: `name` (1-80 characters, the only text a board
card shows), `port` (optional integer 1-65535, empty for vectors not tied to
one port, such as credential reuse) and `description` (1-2000 characters,
holding the evidence already observed - the command run, its key output,
version or banner - and what to test next, so the tester does not repeat
the enumeration). `VectorProposal` is the validated input that the propose
tools and `new_vectors` accept. Validation is strict: one invalid item
rejects the whole call with an error naming the item and field, and nothing
is saved. Duplicates are matched on case-insensitive name plus port, not on
description text; a repeat within one batch is skipped, and scouting also
skips repeats across the whole run, including after a resume. The
orchestrator's board and the Single Agent board (re-sent every turn) show one
line per vector: id, name, port when set, and the first 200 characters of the
description. The assigned pentesting agent and the `{{attack_vector}}` and
`{{foothold_attack_vector}}` prompt placeholders get the full brief. At
backend start, existing databases are migrated: `name` is filled from the
first 80 characters of the old description and `port` stays empty.

## Tool-groups and tool-access model

Which "vulnerability testing" tools an agent may call is organized into
named **tool groups** (`backend/src/core/tool_groups.py`), e.g. `hydra`,
`ftp`, `ssh`, `sqlmap`, `metasploit`, `impacket`. Each group lists the
real tool names it covers and the extra Kali packages it needs; some
groups (like `metasploit`, a ~518MB download) are off by default and
require explicit opt-in. A handful of baseline recon tools (`nmap_scan`,
`searchsploit_search`/`_view`, `nikto_scan`, `whatweb_scan`, `smb_enum`)
and the generic shell/session tools are always on, gated only by the
separate `allow_shell` project setting, never by a tool group.

The project's own `ProjectSettings.enabled_tools` (a list of group ids,
or `None` meaning "every default-enabled group") is the **ceiling** -
the most any agent run in that project could ever be given. From there:

- **Per-vector narrowing**: `dispatch_pentest_batch`'s optional
  `tool_groups` argument can narrow what one specific vector's dispatch
  gets, keyed by vector id. An id not already enabled for the project is
  simply dropped (narrowing only ever shrinks, never grows, the
  project's ceiling).
- **Per-vector expansion**: the only sanctioned way to let a vector
  exceed the project's ceiling is `request_tool_access(vector_id,
  tool_group, reason)`. This **always** pauses for human approval,
  regardless of the project's `should_interrupt` setting - it is itself
  the approval gate. On approval, the tool group is added to that one
  `AttackVector`'s own `extra_tool_groups` list, which persists across
  redispatches of the same vector and only ever grows.

The effective tool set `PentestingAgent` actually receives for a given
dispatch is the project's narrowed ceiling unioned with that vector's own
`extra_tool_groups` - never anything beyond the project's own settings
except through that one human-approved path.

## The project-scope and authorization gate

Every project has exactly one `ProjectScope`
(`backend/src/schemas/project_scheme.py`): a free-text `host_range`
(a single address, CIDR block, or comma-separated mix, parsed by
`scope_parsing.parse_host_range`) plus a `port_range_start`/`port_range_end`.
A project cannot exist without one - it's mandatory at creation.

Before any agent run can start, the project's *current* scope must be
covered by its most recent `AuthorizationAcknowledgment`
(`ProjectScopeService.is_acknowledged`, enforced in
`agent_service.py`, which raises `ScopeNotAcknowledgedException`
otherwise). An acknowledgment snapshots the host range and port range it
actually covers at submission time - not a live reference to the scope -
so widening the scope later doesn't retroactively count as already
acknowledged; `is_acknowledged` checks that every network in the
*current* scope is fully contained within what was acknowledged, and
that the current port range sits inside the acknowledged one.

Host discovery (`ScopeDiscoveryService.discover_hosts`) runs an
`nmap -sn` ping sweep across the project's declared scope and tags each
discovered host as `in_scope` or not against that same scope - it never
expands what's considered authorized. Creating a `Target` row - whether
typed in manually or proposed from a discovery sweep - is validated the
same way either way (`TargetService._validate_target_within_scope`): its
address must fall inside the project's scope networks and any declared
ports inside the scope's port range, or creation is rejected. This closes
off scope being bypassed by simply typing in an out-of-scope host by
hand.

## The foothold-session model

A `Foothold` (`backend/src/schemas/foothold_scheme.py`) represents a
verified credential/connection onto a host, opened deliberately by a
pentesting agent, not inferred automatically. The only way one gets
created is `open_foothold_session(protocol, username, password)`
(`pentesting_tools.create_open_foothold_session_tool`): the host is never
a free parameter - it is always resolved from the pentesting run's own
assigned target, so this can never be pointed at an arbitrary address for
lateral movement. The credential is verified with a real one-shot SSH
login attempt before anything is persisted; only on success is a
`Foothold` row written, with its password encrypted at rest
(`encryption_service.encrypt_secret`) and never logged or echoed back.
Up to `MAX_FOOTHOLDS_PER_TARGET` (5) footholds can exist per target, and
an existing reachable foothold for the same host/protocol/username is
reused rather than duplicated.

A `Foothold` is scoped to the `TestSession` it was opened in
(`test_session_id`) and starts `reachable=True`, `scouted=False`. Acting
on a foothold at all - even just enumerating it - is gated behind the
project's `allow_foothold_pentesting` setting, which defaults to
**off**: this role runs real commands against an internal system reached
through someone else's credentials, which the project spec treats as
meaningfully higher-risk than testing the declared target directly.
`run_foothold_scouting` (read-only local enumeration, proposing
`FootholdAttackVector` candidates such as privilege-escalation paths) is
available regardless of the toggle; only `dispatch_foothold_pentest_batch`
- which actually acts on one of those candidates - is gated on it.

Each time a foothold-scouting or foothold-pentesting sub-agent starts, it
reconnects to the foothold's single named session ("foothold") by
decrypting the stored password and opening a fresh `sshpass`-driven SSH
session; if that reconnect fails for any reason, the `Foothold` is marked
`reachable=False` with a short `unreachable_reason` and the run ends
immediately without ever reaching the model - an unreachable foothold is
terminal and is not retried automatically. `FootholdAttackVector` rows
follow the same `pending` -> `testing` -> `tested_vulnerable` /
`tested_not_vulnerable` / `inconclusive` lifecycle as ordinary
`AttackVector`s, on their own per-foothold board, and a confirmed finding
goes through the same reporting role to produce a `Vulnerability` record.
