from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class AgentCapability(BaseModel):
    name: str
    description: Optional[str] = None

class Agent(BaseModel):
    id: str
    name: str
    description: str
    capabilities: List[str]
    reliability: float = Field(default=0.95, ge=0.0, le=1.0)
    availability: float = Field(default=1.0, ge=0.0, le=1.0)
    performance: float = Field(default=0.92, ge=0.0, le=1.0)
    status: str = Field(default="ONLINE")  # ONLINE, BUSY, IDLE, OFFLINE
    execution_count: int = Field(default=0, ge=0)

class TaskDependency(BaseModel):
    task_id: str
    depends_on_task_id: str

class Task(BaseModel):
    id: str
    name: str
    description: str
    required_capabilities: List[str]
    dependencies: List[str] = []
    expected_input: Optional[str] = None
    expected_output: Optional[str] = None
    status: str = Field(default="PENDING")  # PENDING, READY, RUNNING, COMPLETED, FAILED
    assigned_agent_id: Optional[str] = None
    assigned_agent_name: Optional[str] = None
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None

class Workflow(BaseModel):
    id: str
    user_task: str
    tasks: Dict[str, Task]
    status: str = Field(default="CREATED")  # CREATED, VALIDATED, RUNNING, COMPLETED, FAILED
    created_at: str
    completed_at: Optional[str] = None

class CandidateAgent(BaseModel):
    agent_id: str
    agent_name: str
    matched_capabilities: List[str]
    missing_capabilities: List[str]
    capability_match_score: float
    reliability: float
    availability: float
    performance: float
    final_score: float
    selection_reason: Optional[str] = None

class AgentSelection(BaseModel):
    task_id: str
    task_name: str
    selected_agent: CandidateAgent
    candidate_scores: List[CandidateAgent]

class TraceEvent(BaseModel):
    id: str
    timestamp: str
    workflow_id: str
    task_id: Optional[str] = None
    agent_id: Optional[str] = None
    event_type: str
    message: str
    metadata: Optional[Dict[str, Any]] = None

class OrchestrateRequest(BaseModel):
    user_task: str
    dataset_csv: Optional[str] = None

class OrchestrateResponse(BaseModel):
    workflow_id: str
    workflow: Workflow
    agent_selections: List[AgentSelection]
    traces: List[TraceEvent]
    final_context: Dict[str, Any]
    total_execution_time_sec: float
