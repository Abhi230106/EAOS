const API_BASE_URL = 'http://localhost:8000';

export async function fetchHealth() {
  const res = await fetch(`${API_BASE_URL}/health`);
  if (!res.ok) throw new Error('Health check failed');
  return res.json();
}

export async function fetchAgents() {
  const res = await fetch(`${API_BASE_URL}/agents`);
  if (!res.ok) throw new Error('Failed to fetch agents');
  return res.json();
}

export async function createAgent(agentData) {
  const res = await fetch(`${API_BASE_URL}/agents`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(agentData),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || 'Failed to register agent');
  }
  return res.json();
}

export async function removeAgent(agentId) {
  const res = await fetch(`${API_BASE_URL}/agents/${agentId}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error('Failed to remove agent');
  return res.json();
}

export async function runOrchestration(userTask, datasetCsv = null) {
  const res = await fetch(`${API_BASE_URL}/orchestrate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      user_task: userTask,
      dataset_csv: datasetCsv,
    }),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || 'Orchestration execution failed');
  }
  return res.json();
}

export async function fetchWorkflowTrace(workflowId) {
  const res = await fetch(`${API_BASE_URL}/workflows/${workflowId}/trace`);
  if (!res.ok) throw new Error('Failed to fetch trace');
  return res.json();
}

export async function clearWorkflowTraces(workflowId) {
  const res = await fetch(`${API_BASE_URL}/workflows/${workflowId}/trace`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error('Failed to clear traces');
  return res.json();
}

export async function deleteTraceItem(workflowId, traceId) {
  const res = await fetch(`${API_BASE_URL}/workflows/${workflowId}/trace/${traceId}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error('Failed to delete trace item');
  return res.json();
}
