// Typed client for /api/v1. Same-origin: the Vite dev server (and the Stage 11 container) proxies /api.
import type {
  Agent, AgentAttempt, AgentHealth, AgentMetrics, Attempt, Json, PlanOut, PlanSpec, Preview, Run, RunEvent,
  RequestInterpretation, RunSummary, Sample, SampleBundle, Scenario, ScenarioSummary, SelectionDecision, Weights,
} from './types';
import { getApiKey, signalUnauthorized } from './auth';
import type { Explanation, PageExplanation, PageTopic } from './readable';

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    const headers: Record<string, string> = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const key = getApiKey();
    if (key) headers.Authorization = `Bearer ${key}`;
    res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'NETWORK', 'Cannot reach the EAOS API. Is the backend running on port 8000?');
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!res.ok && res.status >= 500 && !text.trim()) {
    // empty 5xx = the dev/web proxy could not reach the API process (not an API error response)
    throw new ApiError(res.status, 'NETWORK', 'The EAOS API did not answer. Is the backend running on port 8000?');
  }
  let data: unknown = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  const payload = data as { error?: { code: string; message: string }; detail?: unknown } | null;
  if (!res.ok) {
    if (res.status === 401) signalUnauthorized();
    if (payload?.error) throw new ApiError(res.status, payload.error.code, payload.error.message);
    if (Array.isArray(payload?.detail)) {
      // FastAPI request validation (422)
      const msg = (payload!.detail as { loc: unknown[]; msg: string }[]).map((d) => `${d.loc.slice(1).join('.')}: ${d.msg}`).join('; ');
      throw new ApiError(res.status, 'INVALID_REQUEST', msg);
    }
    throw new ApiError(res.status, 'HTTP_' + res.status, text || res.statusText);
  }
  return data as T;
}

const v1 = '/api/v1';
const get = <T,>(p: string) => request<T>('GET', v1 + p);

export interface RunCreate {
  plan?: PlanSpec; objective?: string; planner?: 'auto' | 'llm' | 'rule'; dataset_csv?: string | null;
  artifacts?: Record<string, string> | null;
  max_parallel?: number | null; weights?: Weights | null;
}

export const api = {
  authStatus: () => get<{ auth_required: boolean }>('/auth/status'),
  whoami: () => get<{ principal: string; authenticated: boolean }>('/auth/whoami'),
  ready: () => request<{ status: string; checks: { database: Json } }>('GET', '/health/ready'),
  overview: () => get<Json>('/overview'),
  settings: () => get<Json>('/settings'),
  samples: () => get<Sample[]>('/samples'),
  sample: (name: string) => get<{ name: string; csv: string }>(`/samples/${encodeURIComponent(name)}`),
  bundles: () => get<SampleBundle[]>('/sample-bundles'),
  bundle: (name: string) => get<SampleBundle & { artifacts: Record<string, string> }>(`/sample-bundles/${encodeURIComponent(name)}`),

  scenarios: () => get<ScenarioSummary[]>('/scenarios'),
  scenario: (id: string) => get<Scenario>(`/scenarios/${encodeURIComponent(id)}`),
  interpretRequest: (text: string) => request<RequestInterpretation>('POST', `${v1}/scenarios/interpret`, { request: text }),

  agents: () => get<Agent[]>('/agents'),
  agent: (key: string) => get<Agent>(`/agents/${key}`),
  agentHealth: (key: string) => get<AgentHealth>(`/agents/${key}/health?limit=20`),
  agentMetrics: (key: string) => get<AgentMetrics>(`/agents/${key}/metrics`),
  agentAttempts: (key: string) => get<AgentAttempt[]>(`/agents/${key}/attempts?limit=20`),
  checkAgent: (key: string) => request<Json>('POST', `${v1}/agents/${key}/health-check`),
  setEnabled: (key: string, enabled: boolean) => request<Agent>('PATCH', `${v1}/agents/${key}`, { enabled }),
  setFault: (key: string, failure_rate: number, latency_ms: number) =>
    request<Agent>('PUT', `${v1}/agents/${key}/fault`, { failure_rate, latency_ms }),
  clearFault: (key: string) => request<Agent>('DELETE', `${v1}/agents/${key}/fault`),
  registerAgent: (contract: Json) => request<Agent>('POST', `${v1}/agents`, contract),
  deleteAgent: (key: string) => request<void>('DELETE', `${v1}/agents/${key}`),
  capabilities: () => get<{ capability: string; agents: string[] }[]>('/capabilities'),

  plan: (body: { objective: string; dataset_csv?: string | null; planner: string; artifacts?: Record<string, string> | null }) =>
    request<PlanOut>('POST', `${v1}/plans`, body),
  createRun: (body: RunCreate) => request<Run>('POST', `${v1}/runs`, body),
  runs: (limit = 50) => get<RunSummary[]>(`/runs?limit=${limit}`),
  run: (id: string) => get<Run>(`/runs/${id}`),
  cancelRun: (id: string) => request<Run>('POST', `${v1}/runs/${id}/cancel`),
  events: (id: string) => get<RunEvent[]>(`/runs/${id}/events?limit=2000`),
  attempts: (id: string, key: string) => get<Attempt[]>(`/runs/${id}/tasks/${key}/attempts`),
  selections: (id: string) => get<SelectionDecision[]>(`/runs/${id}/selections`),
  context: (id: string) => get<Record<string, Json>>(`/runs/${id}/context`),
  /** The stored plain-language explanation (D-33), or null when none has been written yet. */
  explanation: async (id: string): Promise<Explanation | null> => {
    try { return await get<Explanation>(`/runs/${id}/explanation`); } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },
  explain: (id: string) => request<Explanation>('POST', `${v1}/runs/${id}/explanation`),
  explainPage: (topic: PageTopic, facts: unknown) => request<PageExplanation>('POST', `${v1}/explain`, { topic, facts }),
  preview: (required_capabilities: string[], weights?: Weights | null) =>
    request<Preview>('POST', `${v1}/selection/preview`, { required_capabilities, weights: weights ?? undefined }),

  llmHealth: () => get<{ default_provider: string; providers: Record<string, Json> }>('/llm/health'),
  llmUsage: () => get<{ totals: Json[]; recent: Json[] }>('/llm/usage?limit=50'),
};

export function wsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${proto}://${window.location.host}${v1}${path}`;
}
