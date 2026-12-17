"""Foothold scouting role's own tool implementations - a narrow, railroaded
set of local-enumeration commands run inside the Foothold's single already-
open session (opened by FootholdScoutingAgent.start_agent's own reconnect
step, before this role's first turn - see roles/agents/foothold_scouting_agent.py),
plus propose_foothold_vector/finish_foothold_scouting mirroring
scouting_tools.py's own propose_attack_vector/finish_scouting exactly.

Unlike scouting_tools.py, every writer tool here is new (there is no
existing Tier-1/2 "local host enumeration" bundle to borrow from) - each
one sends a fixed command into the foothold's session via
KaliManger.run_in_current_session, the persistent-session primitive, not
the one-shot _execute_one_shot (there is no separate "docker exec" for
this role - everything happens inside the one already-open remote shell).
This role never opens, switches, or closes a session itself - there is
exactly one to begin with, so no new_session/switch_session tool is
exposed here at all."""

import asyncio
import shlex
from typing import Callable, List, Optional

from langchain_core.tools import tool

from src.core import db_manager
from src.core.agent import agent_tools, run_registry
from src.core.agent.agent_tools.roles.vector_proposals import (
    dedup_batch,
    format_proposal_result,
    vector_label,
)
from src.core.kali_integration.kali_session import KaliSessionError
from src.schemas.attack_vector_scheme import VectorProposal
from src.schemas.foothold_scheme import FootholdAttackVector

LOCAL_ENUM_TOOL_NAME = "local_enum"
CHECK_SUDO_PRIVILEGES_TOOL_NAME = "check_sudo_privileges"
FIND_SUID_BINARIES_TOOL_NAME = "find_suid_binaries"
LIST_CRON_JOBS_TOOL_NAME = "list_cron_jobs"
READ_FOOTHOLD_FILE_TOOL_NAME = "read_foothold_file"
LIST_PROCESSES_TOOL_NAME = "list_processes"
LIST_LISTENING_PORTS_TOOL_NAME = "list_listening_ports"
PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME = "propose_foothold_vector"
FINISH_FOOTHOLD_SCOUTING_TOOL_NAME = "finish_foothold_scouting"

# Fixed path the bundled local-enum script (K1, a separate subtask) is
# deployed to inside the Kali container - kali_manager.py's own
# _configure_container writes it here, base64-embedded, the same way its
# existing _TELNETLIB_SHIM_SOURCE deployment already works. This tool only
# ever references it by this literal path - it is not this role's job to
# deploy or verify it.
LOCAL_ENUM_SCRIPT_PATH = "/usr/local/bin/local_enum.sh"

# local_enum runs a full enumeration script (LinPEAS-style) - genuinely
# slower than a single fixed command below, so it gets its own, longer
# wait window rather than FOOTHOLD_COMMAND_WAIT_SECONDS.
LOCAL_ENUM_WAIT_SECONDS = 60
# find / across the whole filesystem can take noticeably longer than a
# plain fixed command (sudo -l, ps aux, ...) on a host with a lot of
# mounted storage - a dedicated, longer window rather than the default.
FIND_SUID_BINARIES_WAIT_SECONDS = 30
# Default read window for every other fixed, fast command below.
FOOTHOLD_COMMAND_WAIT_SECONDS = 15

# Writer/reader sets for roles/common.py's make_guarded_tools_node - every
# writer here sends real input into the foothold's session, so all of them
# double as the should_interrupt-gated set (mirrors scouting_tools.py's own
# INTERRUPT_GATED_TOOL_NAMES = WRITER_TOOL_NAMES). No switch_mode/
# new_session/switch_session concept exists for this role at all - there is
# only ever the one foothold session.
WRITER_TOOL_NAMES = {
    LOCAL_ENUM_TOOL_NAME,
    CHECK_SUDO_PRIVILEGES_TOOL_NAME,
    FIND_SUID_BINARIES_TOOL_NAME,
    LIST_CRON_JOBS_TOOL_NAME,
    READ_FOOTHOLD_FILE_TOOL_NAME,
    LIST_PROCESSES_TOOL_NAME,
    LIST_LISTENING_PORTS_TOOL_NAME,
}
READER_TOOL_NAMES = {PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME}
INTERRUPT_GATED_TOOL_NAMES = WRITER_TOOL_NAMES
# No request_port_access equivalent exists for this role - enumerating an
# already-compromised host needs no authorized-ports expansion, so nothing
# here is ALWAYS interrupted regardless of should_interrupt.
ALWAYS_INTERRUPT_TOOL_NAMES: set = set()


async def _run_foothold_command(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    command: str,
    wait_seconds: float,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
) -> str:
    """Shared core of every session-backed tool below - sends `command`
    into the foothold's single already-open session (via
    KaliManger.run_in_current_session, resolved through
    agent_tools.kali_registry.get_manager the same way every other
    category/*.py tool resolves its manager), marks the turn tested, and
    condenses the result through the exact same agent_tools._maybe_condense
    path every other session-backed tool (ftp_command, mysql_query, ...)
    already uses. mark_tested/on_raw_output are only invoked on an actual
    successful session write - a KaliSessionError (the session itself is
    gone) is reported back as a plain error string instead, same as every
    other session-backed tool's own KaliSessionError handling."""
    manager = await agent_tools.kali_registry.get_manager(project_id)
    try:
        raw_output = await manager.run_in_current_session(
            target_id, agent_run_id, command, wait_seconds=wait_seconds
        )
    except KaliSessionError as e:
        return str(e)

    mark_tested()
    on_raw_output(raw_output)
    return await agent_tools._maybe_condense(project_id, command, raw_output, on_enumeration)


def create_local_enum_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(LOCAL_ENUM_TOOL_NAME)
    async def local_enum() -> str:
        """Runs the bundled local-enumeration script (a LinPEAS-style
        privilege-escalation scanner, already deployed and executable
        inside this session) and returns its findings. Call this early -
        it checks a broad range of common privilege-escalation vectors
        (SUID binaries, writable cron jobs, sudo misconfigurations,
        kernel/OS version, ...) in one pass, which otherwise take many
        separate commands to check by hand."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            LOCAL_ENUM_SCRIPT_PATH,
            LOCAL_ENUM_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return local_enum


def create_check_sudo_privileges_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(CHECK_SUDO_PRIVILEGES_TOOL_NAME)
    async def check_sudo_privileges() -> str:
        """Checks what the current foothold user is allowed to run via
        sudo (`sudo -l`) - the single most common privilege-escalation
        starting point. A NOPASSWD entry here means no password prompt
        will block escalate_via_sudo later."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            "sudo -l",
            FOOTHOLD_COMMAND_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return check_sudo_privileges


def create_find_suid_binaries_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(FIND_SUID_BINARIES_TOOL_NAME)
    async def find_suid_binaries() -> str:
        """Scans the filesystem for SUID/SGID binaries (programs that run
        as their owner/group rather than the calling user) - a classic
        privilege-escalation vector when one is unexpectedly writable or
        known-exploitable."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            "find / -perm -4000 -o -perm -2000 -type f 2>/dev/null",
            FIND_SUID_BINARIES_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return find_suid_binaries


def create_list_cron_jobs_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(LIST_CRON_JOBS_TOOL_NAME)
    async def list_cron_jobs() -> str:
        """Lists the current user's own crontab plus the system-wide cron
        directories (/etc/cron.d, cron.daily, cron.hourly, cron.weekly) -
        a scheduled job owned by root but writable by this foothold user
        is a common escalation path."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            "crontab -l 2>/dev/null; ls -la /etc/cron.d/ /etc/cron.daily/ "
            "/etc/cron.hourly/ /etc/cron.weekly/ 2>/dev/null",
            FOOTHOLD_COMMAND_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return list_cron_jobs


def create_read_foothold_file_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(READ_FOOTHOLD_FILE_TOOL_NAME)
    async def read_foothold_file(path: str) -> str:
        """Reads one file's contents on the foothold host (`cat <path>`) -
        for config files, scripts, or anything else local_enum/find_suid_binaries
        pointed at that's worth reading in full.

        Args:
            path: Absolute or relative path to read, e.g.
                "/etc/passwd" or "~/.bash_history".
        """
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            f"cat {shlex.quote(path)}",
            FOOTHOLD_COMMAND_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return read_foothold_file


def create_list_processes_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(LIST_PROCESSES_TOOL_NAME)
    async def list_processes() -> str:
        """Lists every currently running process on the foothold host
        (`ps aux`) - useful for spotting a service running as root, a
        cleartext credential in a process's own command line, or anything
        else interesting about what this host is actually doing."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            "ps aux",
            FOOTHOLD_COMMAND_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return list_processes


def create_list_listening_ports_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    on_enumeration: Callable[[dict], None],
    mark_tested: Callable[[], None],
    on_raw_output: Callable[[str], None],
):
    @tool(LIST_LISTENING_PORTS_TOOL_NAME)
    async def list_listening_ports() -> str:
        """Lists TCP/UDP ports this host is listening on locally (`ss
        -tulnp`, falling back to `netstat -tulnp` if `ss` isn't present) -
        a service only bound to loopback here can be a pivot target not
        visible from outside this host at all."""
        return await _run_foothold_command(
            project_id,
            target_id,
            agent_run_id,
            "ss -tulnp 2>/dev/null || netstat -tulnp 2>/dev/null",
            FOOTHOLD_COMMAND_WAIT_SECONDS,
            on_enumeration,
            mark_tested,
            on_raw_output,
        )

    return list_listening_ports


def create_propose_foothold_vector_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    foothold_id: str,
    has_tested: Callable[[], bool],
    register_proposed: Optional[Callable[[VectorProposal], bool]] = None,
):
    """Mirrors scouting_tools.create_propose_attack_vector_tool - see its
    own docstring for the has_tested gate and register_proposed dedup
    contract. The differences are what gets built and persisted: a
    FootholdAttackVector stamped with foothold_id (no session_id field
    exists on FootholdAttackVector at all, unlike AttackVector - this
    role's vectors are scoped to the Foothold, not a TestSession), persisted
    via db_manager.add_foothold_attack_vector and broadcast via
    run_registry.broadcast_foothold_attack_vector."""

    @tool(PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME)
    async def propose_foothold_vector(vectors: List[VectorProposal]) -> str:
        """Records one or more concrete, specific candidate attack vectors
        found on this foothold. Call this once with every vector you've
        identified so far, after you've actually enumerated the host they're
        about - batch them rather than calling this tool once per vector.
        If any one vector is invalid the whole call is rejected, so fix it
        and send the batch again.

        Each vector has three fields. `name` is a short label naming the
        finding and the escalation idea (e.g. "SUID /usr/local/bin/backup
        world-writable"), not a vague "check this" note. `port` is the port
        it concerns; omit it for a local vector, which is the usual case on
        a foothold. `description` is what the agent that tests this vector
        will read instead of enumerating again, so it must carry what you
        actually observed - the command you ran and its key output lines
        (trimmed), plus any version or permission evidence - and exactly what
        to test next (e.g. "sudo -l: (root) NOPASSWD: /usr/bin/vim. Test
        vim's shell escape, e.g. sudo vim -c ':!sh'"). Do not leave out the
        evidence or the next step."""
        if not has_tested():
            return (
                "You haven't actually run anything against this foothold "
                "yet this run - enumerate something first (e.g. "
                "local_enum, check_sudo_privileges), then propose vectors "
                "based on what you actually found. An unverified guess is "
                "not a candidate vector."
            )

        if not vectors:
            return "vectors cannot be empty."

        def is_known(proposal: VectorProposal) -> bool:
            return register_proposed is not None and not register_proposed(proposal)

        new_proposals, duplicates = dedup_batch(vectors, is_known)

        loop = asyncio.get_running_loop()
        for proposal in new_proposals:
            vector = FootholdAttackVector(
                name=proposal.name,
                port=proposal.port,
                description=proposal.description,
                foothold_id=foothold_id,
                project_id=project_id,
                target_id=target_id,
                discovered_by_run_id=agent_run_id,
            )
            saved = await loop.run_in_executor(None, db_manager.add_foothold_attack_vector, vector)
            await run_registry.broadcast_foothold_attack_vector(saved)

        return format_proposal_result(
            [vector_label(p.name, p.port) for p in new_proposals],
            [vector_label(p.name, p.port) for p in duplicates],
        )

    return propose_foothold_vector


def create_finish_foothold_scouting_tool(on_finish: Callable[[str], None]):
    @tool(FINISH_FOOTHOLD_SCOUTING_TOOL_NAME)
    async def finish_foothold_scouting(summary: str) -> str:
        """Call this once local enumeration of this foothold is complete
        and you've called propose_foothold_vector for every escalation
        path worth testing. Ends the run immediately, even if there's more
        you could check.

        Args:
            summary: A short summary of what was enumerated and proposed.
        """
        on_finish(summary)
        return "Foothold scouting marked as finished. Ending the run now."

    return finish_foothold_scouting
