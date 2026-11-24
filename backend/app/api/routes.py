from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from app.db.session import database_status
from typing import List, Dict, Any
from app.contracts.workflow import (
    Agent as AgentModel, OrchestrateRequest, OrchestrateResponse,
    TraceEvent
)
from app.registry.registry import agent_registry
from app.agents.initial_agents import GenericCustomAgent
from app.runtime.engine import orchestration_engine
from app.telemetry.tracer import execution_tracer
from app.context.shared_context import shared_context

_SUCCESSOR = {"/health/live": None, "/health/ready": None}


def _mark_deprecated(request: Request, response: Response) -> None:
    """Legacy unversioned API (pre-Stage 4 engine). No UI uses it since Stage 10; health probes stay."""
    if request.url.path not in _SUCCESSOR:
        response.headers["Deprecation"] = "true"
        response.headers["Link"] = '</api/v1>; rel="successor-version"'


router = APIRouter(dependencies=[Depends(_mark_deprecated)])

@router.get("/health")
def get_health():
    return {
        "status": "ok",
        "system": "Enterprise Agent Orchestration System (EAOS)",
        "phase": 1,
        "active_agents": len(agent_registry.list_agents())
    }

@router.get("/health/live")
def get_liveness():
    return {"status": "ok"}

@router.get("/health/ready")
async def get_readiness(response: Response):
    db = await database_status()
    ready = bool(db["ok"])
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ready else "not_ready", "checks": {"database": db}}

@router.get("/agents", response_model=List[AgentModel])
def list_agents():
    agents = agent_registry.list_agents()
    return [a.to_model() for a in agents]

@router.post("/agents", response_model=AgentModel, status_code=status.HTTP_201_CREATED)
def register_agent(agent_data: AgentModel):
    existing = agent_registry.get_agent(agent_data.id)
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Agent with ID '{agent_data.id}' is already registered."
        )

    # Create new agent instance using GenericCustomAgent wrapper
    custom_agent = GenericCustomAgent(
        agent_id=agent_data.id,
        name=agent_data.name,
        description=agent_data.description,
        capabilities=agent_data.capabilities,
        reliability=agent_data.reliability,
        availability=agent_data.availability
    )
    agent_registry.register_agent(custom_agent)
    return custom_agent.to_model()

@router.delete("/agents/{agent_id}")
def delete_agent(agent_id: str):
    success = agent_registry.remove_agent(agent_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    return {"message": f"Agent '{agent_id}' successfully removed."}

@router.get("/capabilities")
def get_capabilities():
    agents = agent_registry.list_agents()
    all_caps = set()
    for a in agents:
        all_caps.update(a.capabilities)
    return {"capabilities": sorted(list(all_caps))}

@router.post("/orchestrate", response_model=OrchestrateResponse)
async def orchestrate_workflow(request: OrchestrateRequest):
    if not request.user_task or not request.user_task.strip():
        raise HTTPException(status_code=400, detail="User task cannot be empty.")
    
    try:
        response = await orchestration_engine.execute_workflow(
            user_task=request.user_task,
            dataset_csv=request.dataset_csv
        )
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Orchestration engine failure: {str(e)}")

@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str):
    wf_state = shared_context.get_workflow_state(workflow_id)
    if not wf_state:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    return wf_state

@router.get("/workflows/{workflow_id}/trace", response_model=List[TraceEvent])
def get_workflow_trace(workflow_id: str):
    traces = execution_tracer.get_traces(workflow_id)
    return traces

@router.delete("/workflows/{workflow_id}/trace")
def clear_workflow_trace(workflow_id: str):
    execution_tracer.clear_traces(workflow_id)
    return {"message": f"Trace logs for workflow '{workflow_id}' cleared."}

@router.delete("/workflows/{workflow_id}/trace/{trace_id}")
def delete_trace_event(workflow_id: str, trace_id: str):
    success = execution_tracer.delete_trace_event(workflow_id, trace_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Trace event '{trace_id}' not found.")
    return {"message": f"Trace event '{trace_id}' deleted."}

@router.get("/workflows/{workflow_id}/context")
def get_workflow_context(workflow_id: str):
    wf_state = shared_context.get_workflow_state(workflow_id)
    if not wf_state:
        raise HTTPException(status_code=404, detail=f"Context for workflow '{workflow_id}' not found.")
    return wf_state
