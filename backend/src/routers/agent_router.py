from typing import Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from src.core import db_manager
from src.schemas import (
    AgentLogResponse,
    AgentRunResponse,
    ResponseAttackVector,
    ResponseFoothold,
    ResponseFootholdAttackVector,
)
from src.services import AgentService
from src.utils.exceptions import (
    ProjectDoesNotExistException,
    TargetDoesNotExistException,
    DurationNotDefinedInTarget,
    AgentAlreadyRunningException,
    ModelNotSelectedException,
    ModelNotInstalledException,
    ScopeNotAcknowledgedException,
)

router = APIRouter()


class AgentRunningResponse(BaseModel):
    running: bool
    target_id: Optional[str] = None

class AgentPendingInterruptResponse(BaseModel):
    tool_calls: list[dict]

class AgentPendingInterruptEntry(BaseModel):
    agent_run_id: str
    tool_calls: list[dict]

@router.post(
    "/project/{project_id}/target/{target_id}/agent/start", operation_id="StartAgent"
)
async def start_agent(project_id: str, target_id: str):
    try:
        await AgentService.start_agent(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except DurationNotDefinedInTarget as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except (ModelNotSelectedException, ModelNotInstalledException) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except ScopeNotAcknowledgedException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except AgentAlreadyRunningException as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not start agent: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not start agent",
        )

@router.post(
    "/project/{project_id}/target/{target_id}/agent/pause", operation_id="PauseAgent"
)
async def pause_agent(project_id: str, target_id: str):
    try:
        await AgentService.pause_agent(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not pause agent: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not pause agent",
        )

@router.post(
    "/project/{project_id}/target/{target_id}/agent/finish", operation_id="FinishAgent"
)
async def finish_agent(project_id: str, target_id: str):
    try:
        await AgentService.finish_agent(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not finish agent: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not finish agent",
        )

@router.get(
    "/project/{project_id}/agent_logs",
    response_model=list[AgentLogResponse],
    operation_id="GetProjectAgentLogs",
)
def get_project_agent_logs(project_id: str):
    try:
        return db_manager.get_all_agent_logs_in_project(project_id)
    except Exception as e:
        print(f"Could not fetch agent logs: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch agent logs",
        )

@router.get(
    "/project/{project_id}/agent/running",
    response_model=AgentRunningResponse,
    operation_id="IsProjectAgentRunning",
)
def is_project_agent_running(project_id: str):
    return AgentRunningResponse(
        running=AgentService.is_project_running(project_id),
        target_id=AgentService.get_running_target(project_id),
    )

@router.get(
    "/project/{project_id}/target/{target_id}/agent/run",
    response_model=Optional[AgentRunResponse],
    operation_id="GetTargetAgentRun",
)
def get_target_agent_run(project_id: str, target_id: str):
    try:
        return AgentService.get_run(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch agent run: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch agent run",
        )

@router.get(
    "/project/{project_id}/target/{target_id}/agent/pending_interrupt",
    response_model=Optional[AgentPendingInterruptResponse],
    operation_id="GetTargetPendingInterrupt",
)
def get_target_pending_interrupt(project_id: str, target_id: str):
    try:
        tool_calls = AgentService.get_pending_interrupt(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch pending interrupt: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch pending interrupt",
        )

    if tool_calls is None:
        return None

    return AgentPendingInterruptResponse(tool_calls=tool_calls)

@router.get(
    "/project/{project_id}/target/{target_id}/agent/pending_interrupts",
    response_model=list[AgentPendingInterruptEntry],
    operation_id="GetTargetPendingInterrupts",
)
def get_target_pending_interrupts(project_id: str, target_id: str):
    """Plural counterpart to GetTargetPendingInterrupt - every pending
    interrupt currently live under this target's pipeline, each tagged
    with the real agent_run_id that raised it. Single Agent mode has at
    most one; Multi Agent mode can have several (e.g. two concurrent
    pentesting sub-runs each waiting on their own approval)."""
    try:
        return AgentService.get_pending_interrupts(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch pending interrupts: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch pending interrupts",
        )

@router.get(
    "/project/{project_id}/target/{target_id}/agent/run_tree",
    response_model=list[AgentRunResponse],
    operation_id="GetTargetAgentRunTree",
)
def get_target_agent_run_tree(project_id: str, target_id: str):
    """Every AgentRun under this target's pipeline (every role, not just
    the root) - lets a Multi Agent client group logs by run the same way
    Single Agent mode's single GetTargetAgentRun result already implies
    for its own one row."""
    try:
        return AgentService.get_run_tree(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch agent run tree: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch agent run tree",
        )

@router.get(
    "/project/{project_id}/target/{target_id}/attack_vectors",
    response_model=list[ResponseAttackVector],
    operation_id="GetTargetAttackVectors",
)
def get_target_attack_vectors(project_id: str, target_id: str):
    """The attack-vector board's initial load for this target - live
    updates after that arrive via the AttackVectorUpdate websocket
    message (see run_registry.broadcast_attack_vector), not polling."""
    try:
        return AgentService.get_attack_vectors(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch attack vectors: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch attack vectors",
        )


@router.get(
    "/project/{project_id}/target/{target_id}/footholds",
    response_model=list[ResponseFoothold],
    operation_id="GetTargetFootholds",
)
def get_target_footholds(project_id: str, target_id: str):
    """The Footholds board's initial load for this target - live updates
    after that arrive via the FootholdUpdate websocket message (see
    run_registry.broadcast_foothold), not polling."""
    try:
        return AgentService.get_footholds(project_id, target_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch footholds: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch footholds",
        )


@router.get(
    "/project/{project_id}/target/{target_id}/footholds/{foothold_id}/attack_vectors",
    response_model=list[ResponseFootholdAttackVector],
    operation_id="GetFootholdAttackVectors",
)
def get_foothold_attack_vectors(project_id: str, target_id: str, foothold_id: str):
    """A single Foothold's own local attack-vector sub-list - live updates
    arrive via the FootholdAttackVectorUpdate websocket message."""
    try:
        return AgentService.get_foothold_attack_vectors(project_id, target_id, foothold_id)
    except (ProjectDoesNotExistException, TargetDoesNotExistException) as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        print(f"Could not fetch foothold attack vectors: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not fetch foothold attack vectors",
        )
