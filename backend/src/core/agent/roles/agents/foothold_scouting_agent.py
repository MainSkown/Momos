"""Foothold scouting role: one agent-run per Foothold, local enumeration of
an already-compromised host over its single open session, then
propose_foothold_vector for every privilege-escalation path worth testing.
A legitimate fork of scouting_agent.py's ScoutingAgent, not a
parametrization of it - see the "Each role is its own file/class" decision
in the implementation plan. Only truly generic plumbing (token trimming,
the turn-conflict guard, the stream-and-stop loop) is pulled from
roles/common.py; scouting_agent.py itself is never imported from here.

start_agent's own reconnect-before-first-turn logic (open the Foothold's
single session, or end the run with an unreachable reason before the model
is ever reached) is near-identical to FootholdPentestingAgent's own - the
implementation plan's Scope note 4 explains why that's forked here rather
than shared: at only two occurrences, this codebase's own established
"each role is its own file" convention wins over inventing a new shared
seam in roles/common.py for just two callers."""

import asyncio
import shlex
from typing import (
    Annotated,
    AsyncGenerator,
    List,
    Optional,
    TypedDict,
)
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from src.core import db_manager, encryption_service, ollama_manager
from src.core.agent import run_registry
from src.core.agent import agent_tools
from src.core.kali_integration import kali_registry
from .. import common
from src.core.agent.agent_tools.roles import foothold_scouting_tools
from src.core.agent.agent_tools.roles.vector_proposals import vector_label
from src.schemas.attack_vector_scheme import VectorProposal

_MAX_PROPOSED_VECTORS_SHOWN = 40
# A reconnect exception's str() could in principle be huge (e.g. a verbose
# Docker/library traceback string) - truncated before being persisted into
# Foothold.unreachable_reason, which is meant to be a short human-readable
# note, not a dumping ground for an arbitrarily long error.
_MAX_UNREACHABLE_REASON_CHARS = 2000


class FootholdScoutingState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    proposed_vectors: List[str]
    finish_summary: Optional[str]


class FootholdScoutingAgent:
    def __init__(
        self,
        model_name: str,
        checkpointer: AsyncPostgresSaver,
        project_id: str,
        target_id: str,
        agent_run_id: str,
        foothold_id: str,
        reasoning: Optional[bool] = None,
        context_window: Optional[int] = None,
    ):
        self.project_id = project_id
        self.target_id = target_id
        self.agent_run_id = agent_run_id
        self.foothold_id = foothold_id
        self.checkpointer = checkpointer
        self.ollama_url = ollama_manager.base_url
        self.ollama_headers = ollama_manager.headers
        self.finish_summary: Optional[str] = None
        self.context_window = context_window or common.DEFAULT_CONTEXT_WINDOW_FALLBACK

        self._last_raw_output: Optional[str] = None
        # Monotonic - never cleared, same reasoning as ScoutingAgent's own
        # _has_real_action (see that class's docstring): one enumeration
        # pass can back several propose_foothold_vector calls, not one
        # action per claim the way Single Agent's has_tested/clear_tested
        # cycle works.
        self._has_real_action: bool = False
        self._pending_proposed_vectors: List[str] = []
        # Casefolded label of every vector ever accepted this run - seeded
        # from the checkpoint on resume, see start_agent.
        self._proposed_vector_history: set = set()

        self.tools = agent_tools.build_foothold_scouting_agent_tools(
            project_id,
            target_id,
            agent_run_id,
            foothold_id,
            self._record_enumeration,
            self._has_tested,
            self._mark_tested,
            self._set_last_raw_output,
            self._mark_finished,
        )
        # build_foothold_scouting_agent_tools's own propose_foothold_vector
        # doesn't know about _register_proposed_vector (this class's own
        # dedup bookkeeping, not a generic tool-building concern) -
        # rebuilt here, in place, wired to it, mirroring
        # ScoutingAgent.__init__'s identical rebuild of its own
        # propose_attack_vector.
        self.tools = [
            t
            for t in self.tools
            if t.name != foothold_scouting_tools.PROPOSE_FOOTHOLD_VECTOR_TOOL_NAME
        ] + [
            foothold_scouting_tools.create_propose_foothold_vector_tool(
                project_id,
                target_id,
                agent_run_id,
                foothold_id,
                self._has_tested,
                self._register_proposed_vector,
            )
        ]

        self.changeModel(model_name=model_name, reasoning=reasoning)
        self.app = self._build_graph()

    def _mark_finished(self, summary: str):
        self.finish_summary = summary

    def _record_enumeration(self, entries: dict):
        # No enumeration-state concept for this role (see
        # FootholdScoutingState's own comment) - there is no "authorized
        # ports" board to maintain inside an already-compromised host, and
        # local_enum/check_sudo_privileges/etc.'s own condensed tool output
        # already IS the enumeration record the model sees. Accepted and
        # discarded rather than omitted entirely so this can still be
        # passed as the on_enumeration callback every foothold_scouting_tools
        # factory expects.
        pass

    def _register_proposed_vector(self, proposal: VectorProposal) -> bool:
        """The real dedup check+update propose_foothold_vector needs - see
        foothold_scouting_tools.create_propose_foothold_vector_tool's own
        docstring. Returns False (reject, don't save) for a name+port already
        in _proposed_vector_history; otherwise records its label into both
        that history set and _pending_proposed_vectors (drained into the
        persisted FootholdScoutingState.proposed_vectors by _call_model) and
        returns True."""
        label = vector_label(proposal.name, proposal.port)
        if label.casefold() in self._proposed_vector_history:
            return False
        self._proposed_vector_history.add(label.casefold())
        self._pending_proposed_vectors.append(label)
        return True

    def _mark_tested(self):
        self._has_real_action = True

    def _has_tested(self) -> bool:
        return self._has_real_action

    def _set_last_raw_output(self, raw_output: Optional[str]):
        self._last_raw_output = raw_output

    def _build_graph(self):
        workflow = StateGraph(FootholdScoutingState)
        workflow.add_node("agent", self._call_model)
        tool_node = ToolNode(self.tools)
        workflow.add_node(
            "tools",
            common.make_guarded_tools_node(
                tool_node,
                foothold_scouting_tools.WRITER_TOOL_NAMES,
                foothold_scouting_tools.READER_TOOL_NAMES,
            ),
        )
        workflow.add_edge(START, "agent")
        workflow.add_conditional_edges("agent", self._should_continue, ["tools", END])
        workflow.add_edge("tools", "agent")
        return workflow.compile(checkpointer=self.checkpointer, interrupt_before=["tools"])

    def _render_context_message(self, state: FootholdScoutingState) -> SystemMessage:
        lines = [
            "### Your job: enumerate this already-compromised foothold "
            "host thoroughly, then call propose_foothold_vector for every "
            "privilege-escalation path worth testing. You do not escalate "
            "or exploit anything yourself - that is the foothold-"
            "pentesting role's job, on a later run."
        ]

        proposed_vectors = state.get("proposed_vectors") or []
        if proposed_vectors:
            lines.append("")
            lines.append(
                "### Already proposed - don't repeat these (auto-"
                "maintained, trust this over your own memory of earlier "
                "turns):"
            )
            shown = proposed_vectors[-_MAX_PROPOSED_VECTORS_SHOWN:]
            for v in shown:
                lines.append(f"- {v}")

        return SystemMessage(content="\n".join(lines))

    async def _call_model(self, state: FootholdScoutingState):
        messages = list(state["messages"])
        context_message = self._render_context_message(state)
        trimmed = common.trim_messages_for_model(messages, self.context_window, self.tools)
        response = await self.llm_with_tools.ainvoke(trimmed + [context_message])

        proposed_vectors = list(state.get("proposed_vectors") or [])
        proposed_vectors.extend(self._pending_proposed_vectors)
        self._pending_proposed_vectors = []

        return {
            "messages": [response],
            "proposed_vectors": proposed_vectors,
            "finish_summary": self.finish_summary,
        }

    def _should_continue(self, state: FootholdScoutingState):
        last_message = state["messages"][-1]
        if isinstance(last_message, AIMessage) and last_message.tool_calls:
            return "tools"
        return END

    def changeModel(self, model_name: str, reasoning: Optional[bool] = None):
        self.model_name = model_name
        use_reasoning = True if reasoning is None else reasoning
        chat_ollama_kwargs = dict(
            model=model_name,
            base_url=self.ollama_url,
            reasoning=use_reasoning,
            num_ctx=self.context_window,
        )
        # Only set when a Remote connection's API key header is configured
        # - see scouting_agent.py's own changeModel comment, ported
        # verbatim.
        if self.ollama_headers:
            chat_ollama_kwargs["client_kwargs"] = {"headers": self.ollama_headers}
        llm = ChatOllama(**chat_ollama_kwargs)
        self.llm_with_tools = llm.bind_tools(self.tools)

    async def _reconnect_foothold(self) -> Optional[str]:
        """Opens the Foothold's single session ("foothold", always, since
        this role never has more than one), or returns a short
        "unreachable" reason string instead of raising. On ANY failure -
        a missing/None Foothold row, a decrypt failure, or open_session
        itself raising - the Foothold is persisted as unreachable and
        broadcast, and the returned reason is what start_agent sets
        self.finish_summary to, ending the run before the model is ever
        reached. Returns None on success. The decrypted password only
        ever lives in this method's own local scope - never stored on
        self, never logged."""
        loop = asyncio.get_running_loop()
        foothold = None
        try:
            foothold = await loop.run_in_executor(None, db_manager.get_foothold, self.foothold_id)
            if foothold is None:
                raise ValueError(f"Foothold {self.foothold_id} no longer exists.")
            password = encryption_service.decrypt_secret(foothold.password_encrypted)
            command = (
                f"sshpass -p {shlex.quote(password)} ssh -o StrictHostKeyChecking=no "
                f"-o ConnectTimeout=10 {shlex.quote(foothold.username)}@{foothold.host}"
            )
            manager = await kali_registry.get_manager(self.project_id)
            await manager.open_session(self.target_id, self.agent_run_id, "foothold", command)
        except Exception as e:
            reason = str(e)[:_MAX_UNREACHABLE_REASON_CHARS]
            if foothold is not None:
                foothold.reachable = False
                foothold.unreachable_reason = reason
                updated = await loop.run_in_executor(None, db_manager.update_foothold, foothold)
                await run_registry.broadcast_foothold(updated)
            return reason
        return None

    async def start_agent(
        self,
        start_prompt: str,
        thread_id: str,
        should_interrupt: bool,
        stop_event,
        max_turns: int = 40,
    ) -> AsyncGenerator:
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        existing_state = await self.app.aget_state(config)

        if existing_state.values:
            input_data = None
            self.finish_summary = existing_state.values.get("finish_summary", self.finish_summary)
            self._proposed_vector_history = {
                entry.casefold() for entry in existing_state.values.get("proposed_vectors") or []
            }
            # Deliberately NOT re-attempting the reconnect here - see this
            # module's own docstring / the implementation plan's open
            # question on whether a resumed run should re-verify its
            # session survived a container restart. A resumed run trusts
            # its earlier reconnect (or lack of one, if it already failed
            # and finished) rather than re-checking.
        else:
            input_data = {
                "messages": [("user", start_prompt)],
                "proposed_vectors": [],
            }
            unreachable_reason = await self._reconnect_foothold()
            if unreachable_reason is not None:
                self.finish_summary = f"Foothold unreachable: {unreachable_reason}"
                return

        def is_done() -> bool:
            return self.finish_summary is not None

        def requires_interrupt(tool_call_names) -> bool:
            _, readers = common.turn_conflict(
                tool_call_names,
                foothold_scouting_tools.WRITER_TOOL_NAMES,
                foothold_scouting_tools.READER_TOOL_NAMES,
            )
            if readers:
                return False
            always = bool(tool_call_names & foothold_scouting_tools.ALWAYS_INTERRUPT_TOOL_NAMES)
            return always or (
                should_interrupt
                and bool(tool_call_names & foothold_scouting_tools.INTERRUPT_GATED_TOOL_NAMES)
            )

        async for event in common.run_graph_loop(
            self.app,
            thread_id,
            input_data,
            stop_event,
            self.context_window,
            is_done,
            requires_interrupt,
            max_turns=max_turns,
            check_done_mid_turn=False,
        ):
            yield event
