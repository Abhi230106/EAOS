import uuid
from datetime import datetime
from typing import Dict, List, Optional, Any
from app.contracts.workflow import TraceEvent

class ExecutionTracer:
    def __init__(self):
        # Map workflow_id -> List[TraceEvent]
        self._traces: Dict[str, List[TraceEvent]] = {}

    def trace(
        self,
        workflow_id: str,
        event_type: str,
        message: str,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> TraceEvent:
        event = TraceEvent(
            id=f"trace-{uuid.uuid4().hex[:8]}",
            timestamp=datetime.now().strftime("%H:%M:%S.%f")[:-3],
            workflow_id=workflow_id,
            task_id=task_id,
            agent_id=agent_id,
            event_type=event_type,
            message=message,
            metadata=metadata or {}
        )
        
        if workflow_id not in self._traces:
            self._traces[workflow_id] = []
        self._traces[workflow_id].append(event)
        return event

    def get_traces(self, workflow_id: str) -> List[TraceEvent]:
        return self._traces.get(workflow_id, [])

    def clear_traces(self, workflow_id: Optional[str] = None) -> None:
        if workflow_id:
            if workflow_id in self._traces:
                self._traces[workflow_id] = []
        else:
            self._traces.clear()

    def delete_trace_event(self, workflow_id: str, trace_id: str) -> bool:
        if workflow_id in self._traces:
            orig_len = len(self._traces[workflow_id])
            self._traces[workflow_id] = [e for e in self._traces[workflow_id] if e.id != trace_id]
            return len(self._traces[workflow_id]) < orig_len
        return False

# Global ExecutionTracer instance
execution_tracer = ExecutionTracer()
