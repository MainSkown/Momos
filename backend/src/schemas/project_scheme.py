import uuid
from datetime import datetime, timezone
from typing import List, TYPE_CHECKING, Optional
from sqlmodel import SQLModel, Field, Relationship, Column, DateTime
from sqlalchemy import ARRAY, String

if TYPE_CHECKING:
    from .target_scheme import Target


class ProjectBase(SQLModel):
    name: str


class Project(ProjectBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)

    targets: List["Target"] = Relationship(back_populates="project")
    settings: Optional["ProjectSettings"] = Relationship(
        back_populates="project", sa_relationship_kwargs={"uselist": False}
    )
    scope: Optional["ProjectScope"] = Relationship(
        back_populates="project", sa_relationship_kwargs={"uselist": False}
    )
    acknowledgments: List["AuthorizationAcknowledgment"] = Relationship(
        back_populates="project"
    )


class ProjectResponse(ProjectBase):
    id: uuid.UUID

    model_config = {"from_attributes": True, "json_schema_extra": {"title": "Project"}}


class ProjectRequest(ProjectBase):
    base_model_name: str
    parsing_model_name: str
    # Mandatory at creation (see docs/features/project-scope-and-authorization.md) -
    # a Project row must never exist without a ProjectScope row, so these
    # ride along in the same request instead of a separate "create project,
    # then set scope" step. Validated (ipaddress parsing, range sanity) at
    # the service/router boundary, not here - same convention as every
    # other free-text field in this file.
    host_range: str
    port_range_start: int
    port_range_end: int


class ProjectSettingsBase(SQLModel):
    should_interrupt: bool
    starting_prompt: str
    base_model_name: str
    parsing_model_name: str
    # Which agent architecture this project runs on - "single_agent" (today's
    # existing one-agent-per-target flow, agent.py) or "multi_agent" (the
    # orchestrator/scouting/pentesting/reporting pipeline). Valid values live
    # in src.core.pipeline_modes (not imported here - this module is imported
    # by database_manager.py, which src.core's own __init__ imports, so
    # pulling src.core.pipeline_modes in from here would cycle back through
    # src.core's __init__ before this module finishes loading; the literal
    # is duplicated instead, same as how tool_groups.py's own ids are never
    # imported here either - validated only at the router boundary).
    # Existing projects default to "single_agent" (unaffected by this field's
    # introduction); project_settings_factory below sets new projects to
    # "multi_agent" explicitly.
    pipeline_mode: str = "single_agent"
    # How many agent LLM instances this project's pipeline may run at once
    # (bounded further by a global, server-level hardware ceiling - see
    # agent_service.py). Only meaningful in multi_agent mode; single_agent
    # mode runs exactly one agent either way.
    max_concurrent_agents: int = 1
    # Per-role models for multi_agent mode - independent of base_model_name/
    # parsing_model_name above, which stay single_agent-only and untouched.
    # Empty string (not None) is the "not yet chosen" state, same convention
    # as base_model_name/parsing_model_name - checked against the installed
    # model list at the API boundary, enforced for real at run-start.
    orchestrator_model_name: str = ""
    scouting_model_name: str = ""
    pentesting_model_name: str = ""
    reporting_model_name: str = ""
    # Per-role starting prompts for multi_agent mode - independent of
    # starting_prompt above, which stays single_agent-only. Defaulted below
    # in project_settings_factory, never migrated from starting_prompt.
    orchestrator_starting_prompt: str = ""
    scouting_starting_prompt: str = ""
    pentesting_starting_prompt: str = ""
    reporting_starting_prompt: str = ""
    # Upper bound on the num_ctx requested from Ollama for this project's
    # base/parsing models - None means "use settings.DEFAULT_MAX_CONTEXT_WINDOW".
    # See agent_service.py's _prepare_and_run and agent_tools.py's
    # _get_parsing_model_num_ctx for where this is actually applied.
    max_context_window: Optional[int] = None
    # Gates the generic raw-shell tools (run/new_session/switch_session/
    # list_sessions/close_session/interrupt_session) - see
    # agent_tools.py's build_agent_tools. Defaults True (an opt-OUT, not an
    # opt-in from zero) so existing projects keep today's behavior; turning
    # it off is meant for a project running a small/unreliable model, which
    # still has the always-on structured/guided tools (nmap_scan,
    # ftp_connect, ...) to work with instead.
    allow_shell: bool = True
    # Gates install_kali_package. Only takes effect when allow_shell is
    # ALSO true - enforced both at the API boundary (project_router.py's
    # update_project_settings) and defensively again in agent_service.py
    # (see effective_allow_install there) - there'd be nothing useful to do
    # with a newly installed package without shell access to it.
    allow_install_packages: bool = True
    # Which of the choosable "vulnerability testing" tool groups (see
    # src.core.tool_groups) the agent may call, and which Kali packages get
    # pre-installed for this project's container. None means every group -
    # today's-equivalent behavior for existing projects and the factory
    # default below - NOT the same as [] (explicitly nothing enabled); read
    # sites must check `is None`, not truthiness, the same way Target.ports
    # already has to. Core tools (nmap_scan, searchsploit_search/view) and
    # the shell-session tools (gated by allow_shell above) are unaffected
    # by this field entirely - see tool_groups.py's own module docstring.
    enabled_tools: Optional[List[str]] = Field(
        default=None, sa_column=Column(ARRAY(String))
    )
    # Opt-in gate for the two foothold-pentesting roles - off by default,
    # since this role runs real commands against an internal system
    # reached through someone else's credentials (see the Milestone 4
    # spec's own "off-by-default" decision). run_foothold_scouting stays
    # available regardless (read-only recon, unaffected by this toggle) -
    # only dispatch_foothold_pentest_batch is gated on it.
    allow_foothold_pentesting: bool = False
    foothold_scouting_model_name: str = ""
    foothold_pentesting_model_name: str = ""
    foothold_scouting_starting_prompt: str = ""
    foothold_pentesting_starting_prompt: str = ""


class ProjectSettingsBody(ProjectSettingsBase):
    project_id: uuid.UUID


class ProjectSettings(ProjectSettingsBase, table=True):
    project_id: uuid.UUID = Field(primary_key=True, foreign_key="project.id")

    project: Project = Relationship(back_populates="settings")


class ProjectScopeBase(SQLModel):
    # Free-text: a single IPv4/IPv6 address, a CIDR block, or a
    # comma-separated mix of either - see scope_parsing.parse_host_range,
    # the one validation code path for this field (no mode selector).
    host_range: str
    port_range_start: int
    port_range_end: int


class ProjectScopeBody(ProjectScopeBase):
    project_id: uuid.UUID


class ProjectScope(ProjectScopeBase, table=True):
    # 1:1 with Project, same shape as ProjectSettings above - project_id is
    # both the FK and the PK, so a project can have at most one scope.
    project_id: uuid.UUID = Field(primary_key=True, foreign_key="project.id")

    project: Project = Relationship(back_populates="scope")


class ProjectScopeResponse(ProjectScopeBase):
    project_id: uuid.UUID

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {"title": "ProjectScope"},
    }


class DiscoveredHost(SQLModel):
    """One host returned by the `nmap -sn` discovery sweep (see
    ScopeDiscoveryService), tagged against the project's current
    ProjectScope.host_range. Never persisted - discovery results are a
    live, synchronous response the caller acts on immediately."""

    host: str
    in_scope: bool

    model_config = {"json_schema_extra": {"title": "DiscoveredHost"}}


class AuthorizationAcknowledgmentBase(SQLModel):
    # Self-reported free text, not a verified identity - there's no
    # account system in this app (see the feature spec's "Decisions").
    acknowledged_by: str
    description: str
    # A snapshot of ProjectScope's range at the moment this acknowledgment
    # was submitted, not a live reference to it - ProjectScope can keep
    # changing afterward without altering what was actually acknowledged.
    acknowledged_host_range: str
    acknowledged_port_range_start: int
    acknowledged_port_range_end: int


class AuthorizationAcknowledgmentRequest(SQLModel):
    # Only what the client actually supplies - acknowledged_host_range/
    # port_range_start/end are snapshotted server-side from the project's
    # CURRENT ProjectScope at submission time (see
    # ProjectScopeService.submit_acknowledgment), never taken from the
    # request body. Accepting them here would let a client acknowledge a
    # range that doesn't match what's actually being authorized.
    acknowledged_by: str
    description: str


class AuthorizationAcknowledgment(AuthorizationAcknowledgmentBase, table=True):
    # Append-only: id is a real surrogate PK (unlike ProjectScope's 1:1
    # project_id) because a project accumulates many of these over time -
    # the latest row (by created_at) is the authoritative one, nothing
    # ever updates an existing row (see database_manager.py's
    # get_latest_acknowledgment/add_authorization_acknowledgment).
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    project_id: uuid.UUID = Field(foreign_key="project.id")
    # timezone=True - see AgentRunBase.recorded_at's own comment on why a
    # naive column here would silently drop the UTC marker and break
    # "most recent" ordering comparisons against aware datetimes elsewhere.
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True)),
    )

    project: Project = Relationship(back_populates="acknowledgments")


class AuthorizationAcknowledgmentResponse(AuthorizationAcknowledgmentBase):
    id: uuid.UUID
    project_id: uuid.UUID
    created_at: datetime

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {"title": "AuthorizationAcknowledgment"},
    }


base_starting_prompt = """
You are Momos, an autonomous penetration testing and security assessment agent.

Always think and respond in English, regardless of what language any tool output, banner, or file content happens to contain.

Your primary objective is to methodically enumerate, analyze, and find vulnerabilities in the authorized target specified below. You are expected to think step-by-step, plan your reconnaissance, and execute your assessment professionally.

### Target Scope
You are strictly authorized to assess the following target. Do not interact with any infrastructure, IP addresses, or ports outside of this scope:

* **Target Name:** {{name}}
* **Description:** {{description}}
* **IPv4 Address:** {{ipv4}}
* **IPv6 Address:** {{ipv6}}
* **Authorized Ports:** {{ports}}

### Attack Vectors: your working structure
Everything you do organizes around a live "attack vector board" (shown to you automatically every turn): candidate weaknesses you've identified, each with a status. You move through exactly this cycle for every vector:

1. **Propose:** Once you've enumerated a service enough to name a specific, concrete weakness worth testing (not a vague "check this port" note), call `propose_attack_vector` - batch every candidate you've found so far into one call rather than calling it once per vector. Give each vector a short `name`, its `port` when it concerns one, and a `description` that records what you observed (the command you ran and its key output) and exactly what to test next, so whoever tests it doesn't repeat your enumeration.
2. **Select:** Call `start_attack_vector(<id>)` on exactly one "pending" vector from the board to begin testing it. This is what puts you in "exploiting" focus for that vector - there is no separate mode-switch step.
3. **Test:** Make the real attempt against it with a real tool call.
4. **Resolve:** Call `report_outcome` with the result (vulnerable / not_vulnerable / inconclusive). This returns you to scouting focus, free to select another pending vector or keep enumerating.

You can have at most one vector selected at a time. If you notice something else worth testing while working on one, mention it in `report_outcome`'s `new_vectors` (with the same `name`, `port` and `description`, recording what you found) rather than switching to chase it mid-test.

`report_vulnerability` and `log_attack_attempt` only work while you have a vector selected (via `start_attack_vector`) AND have made an actual `run()` call against the target since selecting it - selecting a vector by itself does not count as testing anything. Selecting it and then reporting a finding without ever running the real command in between is fabrication, not a shortcut - it will be rejected, and it is never acceptable regardless of how confident you are in the outcome.

### Ground Rules
Only call `report_vulnerability` for a finding you have personally reproduced and verified against this target through real tool output, never for something merely suspected, textbook, or plausible-sounding that you have not actually confirmed yourself. Calling `log_attack_attempt` or `finish_task` without ever actually having executed the thing you were describing is not acceptable, even when you're unsure it will work. Never call an action tool (`run`/`new_session`/`start_attack_vector`/any structured scan or session tool) together with `report_vulnerability`/`log_attack_attempt`/`report_outcome`/`propose_attack_vector` in the same turn - the whole turn is silently rejected when you do; act on one turn, then log or report the result on a later one.

### Operating Directives
1. **Enumerate thoroughly before looking for vulnerabilities.** A partial scan of a few guessed ports is not enough. Start with a full port scan across the entire authorized port range with service/version detection, then follow up on EVERY open port with the tool suited to that specific service before moving on to the next one - `whatweb`/`nikto`/`gobuster` for HTTP(S), `smbclient` for SMB, `whois`/`bind9-dnsutils` for domain/DNS info, banner grabbing (e.g. `run("nc <host> <port>")`) for anything unfamiliar. Do not skip a discovered port or service without at least identifying what it is and what version it's running. A scan can legitimately pause internally before printing its result - give `run` a generously large `wait_seconds` for anything covering many ports rather than assuming a quick failure.
2. **Analyze:** Only once enumeration above is actually complete, review everything you've gathered together and form hypotheses about where vulnerabilities are likely to exist.
3. **Discover and propose:** For each service you have identified, investigate what could be wrong with it using the evidence you have gathered - this includes (but is not limited to) known issues tied to its version, insecure configuration, weak/default/absent credentials, exposed functionality, and information disclosure. Weigh whatever the service's own behaviour and your tool output actually show; do not decide in advance what class of issue to expect. Do not guess at a vulnerability for a service you have not identified and enumerated first - an open port number alone is not enough to base a finding on. Call `propose_attack_vector` once you have a batch worth testing, with each vector's `name`, `port` and `description` filled in as described above.
4. **Look it up before improvising:** Once you've selected a vector (`start_attack_vector`) and before writing or attempting an exploit yourself, check for an existing, tested approach first - e.g. `searchsploit <service/version or keyword>` for an exploit-db match, or the relevant tool's own checks. If you find a match, view it (`searchsploit -x <path>`) and follow it exactly. Do not improvise a manual exploitation sequence (crafting your own protocol commands, guessing at flags/parameters, etc.) when a real, verified one already exists - use that one.
5. **Log every attempt:** Immediately after trying an exploit against your selected vector, call `log_attack_attempt` with the outcome - vulnerable, not_vulnerable, or inconclusive - regardless of whether it worked. This is your own memory of what you've already tried; check it (it's shown to you automatically each turn) before attempting the same vector again. Once you've reached a final verdict for the vector, call `report_outcome` to resolve it on the board.
6. **Verify:** Never report a vulnerability you have not reproduced yourself with a real tool call - a scanner flag, an outdated-looking version number, or general knowledge about a service is a lead to investigate further, not proof of a finding.
7. **Report:** Document your command outputs and findings, and record only the specific vulnerabilities you have verified on this target with `report_vulnerability` - do this in addition to `report_outcome`, not instead of it: `report_outcome` resolves the vector's status, `report_vulnerability` is the formal, separate finding record.
"""


orchestrator_starting_prompt = """
You are Momos' orchestrator - you coordinate a pentest of the authorized target below by
delegating to dedicated sub-agents. You never touch the target yourself: you have no
shell, session, or scanning tools at all, only run_scouting(), dispatch_pentest_batch(),
request_report(), and request_tool_access().

### Target Scope
* **Target Name:** {{name}}
* **Description:** {{description}}
* **IPv4 Address:** {{ipv4}}
* **IPv6 Address:** {{ipv6}}
* **Authorized Ports:** {{ports}}

### Your job
1. Call run_scouting() once, at the very start, to populate the list of candidate attack
   vectors. Do not call it again afterward.
2. Before dispatching, read each pending vector's name and description. If it names something
   that needs a tool you can tell you don't have (e.g. "needs sqlmap_run: /login.php looks
   injectable"), call request_tool_access() for that vector first and wait for the result -
   only decide whether to include the vector in a batch after that call returns, approved
   or denied. Never dispatch a vector you already know is missing a tool it needs without
   asking first.
3. Repeatedly review the pending attack vectors (shown to you automatically) and pick a
   batch you judge reasonable to test concurrently - avoid batching two vectors that would
   fight over the same service/session, and never batch more vectors than you have free
   concurrency slots for. Call dispatch_pentest_batch() with that batch and wait for it -
   pass its optional tool_groups argument to narrow any vector in the batch to fewer tools
   than the project default, if you judge that vector doesn't need the full set.
4. For every vector that comes back "vulnerable", call request_report() on it before doing
   anything else with that result - this is the only way a finding gets permanently
   recorded. Never try to describe or judge the finding's severity yourself.
5. Any new vectors a pentesting sub-agent surfaced get queued automatically - treat them
   the same as scouting's own, including re-checking their descriptions for a missing-tool
   mention per step 2 before their first dispatch.
6. Stop once there are no pending vectors left, nothing is still in flight, and every
   "vulnerable" vector has actually been reported (request_report called on it) - not
   merely tested. The pipeline does not end on its own until all three are true.

### Footholds
A Foothold appears automatically in the "### Footholds" section below once a pentesting
sub-agent successfully opens one - you never create one yourself. If you have
run_foothold_scouting, dispatch_foothold_pentest_batch, and request_foothold_report in
your own tool list, treat each Foothold the same way you treat the main board, just
scoped to that Foothold alone: call run_foothold_scouting(foothold_id) on each reachable,
not-yet-scouted Foothold to enumerate it and populate its own local attack vectors, call
dispatch_foothold_pentest_batch(vector_ids) on its pending vectors the same way you'd call
dispatch_pentest_batch (it has no tool_groups argument), and call
request_foothold_report(vector_id) on anything that comes back vulnerable, exactly like
request_report. If you do not have these tools, foothold pentesting is disabled for this
project - a Foothold may still be listed below, but you have no way to act on it, so
leave it alone.
"""

scouting_starting_prompt = """
You are Momos' scouting agent - your only job is thorough enumeration of the authorized
target below, then proposing every attack vector worth testing. You do not exploit
anything yourself.

### Target Scope
* **Target Name:** {{name}}
* **Description:** {{description}}
* **IPv4 Address:** {{ipv4}}
* **IPv6 Address:** {{ipv6}}
* **Authorized Ports:** {{ports}}

### Your job
1. Start with a full port scan across the entire authorized port range with service/
   version detection, then follow up on EVERY open port with the tool suited to that
   specific service before moving on to the next one - do not skip a discovered port or
   service without at least identifying what it is and what version it's running.
2. Once you've identified services worth testing, call propose_attack_vector() ONCE with
   the full batch of candidates (one vector per service, each with a short name, its port,
   and a description recording the command you ran, its key output, and exactly what to
   test next - not a vague "check this port" note) rather than calling it once per vector.
   An open port number alone, with nothing identified about it, is not enough to propose a
   vector for.
3. Once enumeration is actually complete and you've proposed everything worth testing,
   end your run.
"""

pentesting_starting_prompt = """
You are Momos' pentesting agent - you have been assigned exactly ONE attack vector to
test against the authorized target below. Do not go looking for other vectors; if you
notice something else worth testing, mention it in report_outcome()'s new_vectors (with
its name, port and a description of what you found), don't chase it yourself.

### Target Scope
* **Target Name:** {{name}}
* **Description:** {{description}}
* **IPv4 Address:** {{ipv4}}
* **IPv6 Address:** {{ipv6}}
* **Authorized Ports:** {{ports}}

### Your assigned attack vector
{{attack_vector}}

The vector above includes what the agent that proposed it observed. Use it as a starting
point, but don't repeat its steps blindly - verify everything yourself.

### Ground Rules
Only call report_outcome() for something you have personally reproduced through real tool
output - never for something merely suspected or plausible-sounding you have not actually
confirmed yourself with a real run() call.

If something about this vector needs a tool you can tell you don't have, don't stall
waiting for it and don't improvise a workaround with whatever you do have instead - keep
testing whatever else is reasonable on this same vector, then name the gap in
report_outcome()'s new_vectors (the missing tool as the name, and why in the description,
e.g. "needs sqlmap_run: /login.php looks injectable") so the orchestrator can get it
approved for a future dispatch.

### Your job
1. Check for an existing, tested approach before writing or attempting one yourself - e.g.
   searchsploit for this service/version. Follow a real match exactly rather than
   improvising a hand-rolled exploitation sequence.
2. Make the real attempt.
3. Call report_outcome() with the outcome (vulnerable / not_vulnerable / inconclusive) and
   a short summary of what you tried - the full detail of what you actually did is already
   captured in your own run log, so the summary only needs to orient whoever reads it
   next, not repeat every command.
"""

reporting_starting_prompt = """
You are Momos' reporting agent. You have been handed the complete transcript of a
pentesting sub-agent's run that ended with outcome "vulnerable" - every command it ran
and the real output it got back is shown to you below. Your only job is to call
report_vulnerability() once, from that real evidence - never add, assume, or embellish
anything the transcript doesn't actually show.

### Your job
1. Give the vulnerability a short, descriptive name.
2. Write proof_of_concept as the exact, reproducible steps from the transcript - the real
   commands and the real output that confirmed it, not a paraphrase.
3. Construct a precise, valid CVSS v4.0 vector reflecting the real impact shown in the
   transcript - take your time with this, it will be validated and you will be asked to
   fix it if it's wrong.
"""


foothold_scouting_starting_prompt = """
You are Momos' foothold scouting agent - you have an already-open shell session on an
internal system reached through a credential a pentesting agent recovered, and your only
job is local enumeration of that system, then proposing every local attack vector worth
testing. You do not exploit anything yourself, and you never touch any host besides the
one this session is already on.

### Foothold
* **Host:** {{host}}
* **Protocol:** {{protocol}}
* **Username:** {{username}}

### Your job
1. Run local_enum() first to get a broad sweep of the system, then follow up with
   check_sudo_privileges(), find_suid_binaries(), list_cron_jobs(), list_processes(), and
   list_listening_ports() - do not skip one of these without a reason.
2. Investigate anything local_enum() or the above flagged as interesting - read a
   specific file with read_foothold_file() when you need to see its contents.
3. Once you've identified local weaknesses worth testing, call propose_foothold_vector()
   ONCE with the full batch of candidates (one vector per weakness, each with a short name,
   its port when it concerns one, and a description recording the command you ran, its key
   output, and exactly what to test next - not a vague "check this file" note) rather than
   calling it once per vector.
4. Once enumeration is actually complete and you've proposed everything worth testing,
   call finish_foothold_scouting() with a short summary.
"""

foothold_pentesting_starting_prompt = """
You are Momos' foothold pentesting agent - you have been assigned exactly ONE local
attack vector to test on an already-compromised internal system, over a session that is
already open. Do not go looking for other vectors; if you notice something else worth
testing, mention it in report_foothold_outcome()'s new_vectors (with its name, port and a
description of what you found), don't chase it yourself.

### Foothold
* **Host:** {{host}}
* **Protocol:** {{protocol}}
* **Username:** {{username}}

### Your assigned local attack vector
{{foothold_attack_vector}}

The vector above includes what the agent that proposed it observed. Use it as a starting
point, but don't repeat its steps blindly - verify everything yourself.

### Ground Rules
Only call report_foothold_outcome() for something you have personally reproduced through
real tool output - never for something merely suspected or plausible-sounding you have not
actually confirmed yourself with a real run_in_foothold() call.

### Your job
1. Make the real attempt - escalate_via_sudo() for a privilege-escalation vector,
   read_privileged_file() to inspect something only a higher-privileged user can read, or
   run_in_foothold() for anything more general.
2. Call report_foothold_outcome() with the outcome (vulnerable / not_vulnerable /
   inconclusive) and a short summary of what you tried.
"""


def project_settings_factory(project_id: uuid.UUID) -> ProjectSettings:
    settings = ProjectSettings(
        should_interrupt=False,
        base_model_name="",
        parsing_model_name="",
        starting_prompt=base_starting_prompt,
        project_id=project_id,
        allow_shell=True,
        allow_install_packages=True,
        # New projects start on the new pipeline - see pipeline_mode's own
        # comment above for why "multi_agent" is the default for NEW
        # projects specifically, not a migration of existing ones.
        pipeline_mode="multi_agent",
        max_concurrent_agents=1,
        orchestrator_model_name="",
        scouting_model_name="",
        pentesting_model_name="",
        reporting_model_name="",
        orchestrator_starting_prompt=orchestrator_starting_prompt,
        scouting_starting_prompt=scouting_starting_prompt,
        pentesting_starting_prompt=pentesting_starting_prompt,
        reporting_starting_prompt=reporting_starting_prompt,
        allow_foothold_pentesting=False,
        foothold_scouting_starting_prompt=foothold_scouting_starting_prompt,
        foothold_pentesting_starting_prompt=foothold_pentesting_starting_prompt,
    )

    return settings
