"""Single Agent mode's own Attack Vector tools - propose_attack_vector,
start_attack_vector, report_outcome - giving it the same discover-then-work
pipeline multi-agent mode already has (scouting_tools.py/pentesting_tools.py),
but as one agent doing both discovery and testing itself: no dispatch/
orchestration step, since there's only one agent to pick its own next
vector. Lives under agent_tools/roles/ (not agent_tools's own top level)
purely to reuse run_registry.broadcast_attack_vector - agent_tools's top
level can't import run_registry at module level (run_registry imports
agent_tools, so that would cycle); this module, like scouting_tools.py/
pentesting_tools.py, is instead deferred-imported from inside
agent_tools.build_agent_tools.

Unlike pentesting's report_outcome (one AttackVector bound at tool-build
time, since a pentesting sub-agent only ever works one), the single agent
works every vector in the same run, one at a time - start_attack_vector
is the selection step (PENDING -> TESTING) that makes report_outcome's
"resolve whichever vector is current" signature possible without an
attack_vector_id argument, and is what makes the TESTING column on the
Kanban board meaningful for a single-agent run too."""

import asyncio
from typing import Callable, List, Literal, Optional
from langchain_core.tools import tool
from src.core import db_manager
from src.core.agent import agent_tools, run_registry
from src.core.agent.agent_tools.roles.vector_proposals import (
    dedup_batch,
    format_proposal_result,
    vector_label,
)
from src.core.agent.agent_tools.roles.vector_rendering import render_vector_brief
from src.schemas.attack_vector_scheme import AttackVector, AttackVectorStatus, VectorProposal

PROPOSE_ATTACK_VECTOR_TOOL_NAME = "propose_attack_vector"
START_ATTACK_VECTOR_TOOL_NAME = "start_attack_vector"
REPORT_OUTCOME_TOOL_NAME = "report_outcome"

_OUTCOME_TO_STATUS = {
    "vulnerable": AttackVectorStatus.TESTED_VULNERABLE,
    "not_vulnerable": AttackVectorStatus.TESTED_NOT_VULNERABLE,
    "inconclusive": AttackVectorStatus.INCONCLUSIVE,
}


def _new_pending_vector(
    proposal: VectorProposal,
    project_id: str,
    target_id: str,
    agent_run_id: str,
) -> AttackVector:
    return AttackVector(
        name=proposal.name,
        port=proposal.port,
        description=proposal.description,
        project_id=project_id,
        target_id=target_id,
        discovered_by_run_id=agent_run_id,
        session_id=run_registry.current_session_id_for_target(target_id),
    )


def create_propose_attack_vector_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    has_tested: Callable[[], bool],
):
    """Same shape as scouting_tools.create_propose_attack_vector_tool -
    batched, gated on has_tested() so the agent can't fabricate vectors
    before actually scanning/probing anything. There is no cross-call
    dedup in this flow, so only duplicates inside one batch collapse."""

    @tool(PROPOSE_ATTACK_VECTOR_TOOL_NAME)
    async def propose_attack_vector(vectors: List[VectorProposal]) -> str:
        """Records one or more concrete, specific candidate attack vectors
        for this target. Call this once with every vector you've identified
        so far, after you've actually enumerated the services they're
        about - batch them rather than calling this tool once per vector.
        If any one vector is invalid the whole call is rejected, so fix it
        and send the batch again.

        Each vector has three fields. `name` is a short label naming the
        service/version and the weakness (e.g. "vsftpd 2.3.4 backdoor"),
        not a vague "check this port". `port` is the port it concerns;
        omit it when the vector is not tied to one port. `description` is
        what you will read when you test this vector yourself, so it must
        carry what you actually observed - the command you ran and its key
        output lines (trimmed), plus any version/banner evidence - and
        exactly what to test next (e.g. "nmap -sV -p21: 21/tcp open ftp
        vsftpd 2.3.4. Test the smiley-face backdoor, EDB-ID 49757"). Do not
        leave out the evidence or the next step."""
        if not has_tested():
            return (
                "You haven't actually run anything against the target yet "
                "this run - scan or probe something first (e.g. "
                "nmap_scan), then propose vectors based on what you "
                "actually found. An unverified guess is not a candidate "
                "vector."
            )

        if not vectors:
            return "vectors cannot be empty."

        new_proposals, duplicates = dedup_batch(vectors, lambda proposal: False)

        loop = asyncio.get_running_loop()
        recorded = []
        for proposal in new_proposals:
            vector = _new_pending_vector(proposal, project_id, target_id, agent_run_id)
            saved = await loop.run_in_executor(None, db_manager.add_attack_vector, vector)
            await run_registry.broadcast_attack_vector(saved)
            recorded.append(f"{saved.id}: {vector_label(saved.name, saved.port)}")

        return format_proposal_result(
            recorded,
            [vector_label(p.name, p.port) for p in duplicates],
        )

    return propose_attack_vector


def create_start_attack_vector_tool(
    target_id: str,
    get_current_vector_id: Callable[[], Optional[str]],
    set_current_vector_id: Callable[[Optional[str]], None],
    clear_tested: Callable[[], None],
):
    """Selection step with no multi-agent equivalent (a pentesting sub-agent
    is always already assigned its one vector at construction) - flips a
    "pending" vector to "testing" and remembers it as the one
    report_outcome will resolve. clear_tested() on selection requires a
    FRESH real tool call before report_outcome can resolve THIS vector,
    rather than letting old evidence from a previously resolved vector (or
    from scouting) carry over."""

    @tool(START_ATTACK_VECTOR_TOOL_NAME)
    async def start_attack_vector(attack_vector_id: str) -> str:
        """Marks one "pending" attack vector as the one you're about to
        test now (moves it to "testing"), and remembers it as the target of
        your next report_outcome call. Only one vector can be selected at a
        time - call report_outcome to resolve it before selecting another.

        Args:
            attack_vector_id: The id of a currently "pending" attack vector
                from the list you've been shown.
        """
        if get_current_vector_id() is not None:
            return (
                "A vector is already selected and not yet resolved - call "
                "report_outcome for it first before starting another."
            )

        loop = asyncio.get_running_loop()
        vector = await loop.run_in_executor(None, db_manager.get_attack_vector, attack_vector_id)
        if vector is None or str(vector.target_id) != str(target_id):
            return f"{attack_vector_id}: not found."
        if vector.status != AttackVectorStatus.PENDING:
            return f"{attack_vector_id}: not pending (status={vector.status.value}) - skipped."

        vector.status = AttackVectorStatus.TESTING
        vector = await loop.run_in_executor(None, db_manager.update_attack_vector, vector)
        await run_registry.broadcast_attack_vector(vector)

        set_current_vector_id(attack_vector_id)
        clear_tested()

        return (
            f"Selected {attack_vector_id}.\n{render_vector_brief(vector)}\n"
            "Test it for real, then call report_outcome."
        )

    return start_attack_vector


def create_report_outcome_tool(
    project_id: str,
    target_id: str,
    agent_run_id: str,
    get_current_vector_id: Callable[[], Optional[str]],
    set_current_vector_id: Callable[[Optional[str]], None],
    has_tested: Callable[[], bool],
    clear_tested: Callable[[], None],
    get_last_raw_output: Optional[Callable[[], Optional[str]]] = None,
):
    """Same resolution logic as pentesting_tools.create_report_outcome_tool
    (status/result_summary update, new_vectors enqueued as fresh pending
    rows), except the vector being resolved is whichever one
    start_attack_vector most recently selected (get_current_vector_id),
    not one bound at tool-build time - and, unlike pentesting's version,
    this does NOT end the run: the single agent picks its own next pending
    vector afterward.

    `get_last_raw_output`, when given, feeds the same
    agent_tools._verify_claim_against_evidence second opinion
    pentesting_tools.create_report_outcome_tool already gates a
    "vulnerable" claim on - this tool previously had no such check at all
    (only the has_tested() proof-of-A-call gate above, which only proves
    THAT a run() happened, never what it showed). Optional/defaulted to
    None (check skipped, the old behavior unchanged) purely so every
    existing caller that doesn't pass it keeps building a working tool -
    a caller that wires in a real raw-output source gets the stricter,
    correct gate."""

    @tool(REPORT_OUTCOME_TOOL_NAME)
    async def report_outcome(
        outcome: Literal["vulnerable", "not_vulnerable", "inconclusive"],
        summary: str,
        new_vectors: Optional[List[VectorProposal]] = None,
    ) -> str:
        """Reports the final outcome of testing your currently selected
        attack vector (see start_attack_vector). Call this exactly once per
        vector, after you've actually made the real attempt - never
        speculatively.

        Args:
            outcome: "vulnerable" if you reproduced the issue yourself with
                a real tool call, "not_vulnerable" if you tested it and it
                does not hold up, "inconclusive" if you genuinely could not
                determine either way after a real attempt.
            summary: A short summary of what you did and found.
            new_vectors: Any OTHER candidate attack vectors you noticed
                while testing this one - each becomes a new pending vector.
                Each item is {name, port, description}. Put in `description`
                what you observed (the command you ran and its key output
                lines) and what to test next, so that whoever tests the new
                vector does not repeat your work. Omit `port` when the
                vector is not tied to one port. Leave empty if you didn't
                notice anything else.
        """
        attack_vector_id = get_current_vector_id()
        if attack_vector_id is None:
            return "No attack vector currently selected - call start_attack_vector first."
        if not has_tested():
            return (
                "You haven't actually run anything against the target "
                "since selecting this vector - call run() to make the "
                "real attempt first. report_outcome requires a real tool "
                "result you have seen, not just a plan for one."
            )

        if outcome == "vulnerable" and get_last_raw_output is not None:
            verification_error = await agent_tools._verify_claim_against_evidence(
                project_id, "attack outcome", summary, get_last_raw_output()
            )
            if verification_error:
                return verification_error

        loop = asyncio.get_running_loop()

        vector = await loop.run_in_executor(None, db_manager.get_attack_vector, attack_vector_id)
        if vector is not None:
            vector.status = _OUTCOME_TO_STATUS[outcome]
            vector.result_summary = summary
            vector = await loop.run_in_executor(None, db_manager.update_attack_vector, vector)
            await run_registry.broadcast_attack_vector(vector)

        for proposal in new_vectors or []:
            vector = _new_pending_vector(proposal, project_id, target_id, agent_run_id)
            vector = await loop.run_in_executor(None, db_manager.add_attack_vector, vector)
            await run_registry.broadcast_attack_vector(vector)

        set_current_vector_id(None)
        clear_tested()

        return f"Recorded outcome for {attack_vector_id}: {outcome}. Pick another pending vector, or finish_task if none remain."

    return report_outcome
