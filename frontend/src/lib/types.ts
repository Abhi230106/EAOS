// Shapes returned by the EAOS /api/v1 endpoints (see backend/app/api/v1).

export type TaskState =
  | 'PENDING' | 'READY' | 'RUNNING' | 'RETRYING' | 'SUCCEEDED' | 'FAILED' | 'TIMED_OUT' | 'CANCELLED' | 'BLOCKED';
export type RunState = 'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'PARTIALLY_SUCCEEDED' | 'FAILED' | 'CANCELLED';
export type AgentStatus = 'ONLINE' | 'DEGRADED' | 'OFFLINE' | 'DISABLED';
export type FindingsKind = 'computed' | 'model_generated' | 'mixed';
export type Json = Record<string, unknown>;

export interface ApiErrorBody { error: { code: string; message: string } }

export interface Agent {
  agent_key: string; name: string; version: string; description: string; runtime_type: string;
  status: AgentStatus; enabled: boolean; executable: boolean; capabilities: string[];
  max_concurrency: number; timeout_s: number; cost_hint: number; permitted_tools: string[];
  input_schema: Json; output_schema: Json; last_heartbeat_at: string | null; created_at: string; updated_at: string;
  fault?: Fault | null;
}

/** Simulated degradation set by an operator (D-32); injected failures are labelled as simulated. */
export interface Fault { failure_rate: number; latency_ms: number; set_by: string | null; set_at: string | null }

export interface HealthCheck { status: AgentStatus; latency_ms: number | null; detail: Json | null; checked_at: string }
export interface AgentHealth { agent_key: string; status: AgentStatus; recent_checks: HealthCheck[] }

export interface AgentMetrics {
  agent_key: string; samples: number; successes: number; failures: number; timeouts: number;
  reliability: number; p50_ms: number | null; window: number; prior: { alpha: number; beta: number }; in_flight: number;
}

export interface AgentAttempt {
  run_id: string; task_key: string; attempt_no: number; state: TaskState; started_at: string;
  duration_ms: number | null; error_code: string | null; injected?: boolean;
}

export interface InputSpec { ref?: string; value?: unknown }

export interface TaskSpec {
  key: string; title: string; description?: string; required_capabilities: string[];
  inputs?: Record<string, InputSpec | unknown>; depends_on: string[]; optional?: boolean;
  timeout_s?: number | null;
}

export interface PlanSpec {
  objective: string; tasks: TaskSpec[]; planner: 'rule' | 'llm' | 'manual'; model?: string | null; rationale?: string | null;
}

export interface PlanAttempt {
  round: number; provider: string; model: string; issues: string[]; tokens_in: number | null;
  tokens_out: number | null; latency_ms: number; corrections?: string[];
}

export interface PlanOut {
  plan: PlanSpec; planner_requested: string; planner_used: 'llm' | 'rule'; fallback_reason: string | null;
  warnings: string[]; attempts: PlanAttempt[]; rationale_kind: string;
}

export interface RunTask {
  id: string; task_key: string; title: string; description: string; state: TaskState; required_capabilities: string[];
  depends_on: string[]; inputs: Record<string, InputSpec>; optional: boolean; attempt_count: number;
  assigned_agent_id: string | null; assigned_agent_key: string | null; output: Json | null; findings_kind: FindingsKind | null;
  error: (Json & { code?: string; message?: string }) | null; started_at: string | null; finished_at: string | null;
}

export interface RunSummary {
  id: string; objective: string; planner: string; state: RunState; options: Json; error: Json | null;
  created_at: string; started_at: string | null; finished_at: string | null;
}

export interface Run extends RunSummary { active: boolean; dataset_id: string | null; tasks: RunTask[] }

export interface RunEvent {
  type: 'event'; seq: number; run_id: string; run_task_id: string | null; agent_id: string | null;
  event_type: string; message: string; payload: Json | null; created_at: string;
}

export interface Attempt {
  attempt_no: number; agent_key: string; state: TaskState; started_at: string; finished_at: string | null;
  duration_ms: number | null; error: Json | null; metrics: Json | null;
}

export interface Candidate {
  agent_key: string; rank: number; score: number; cost_hint: number;
  features: Record<'capability' | 'reliability' | 'availability' | 'performance', number>;
  contributions: Record<string, number>; evidence: Json;
}

export interface SelectionDecision {
  run_task_id: string; attempt_no: number; chosen_agent_id: string | null; weights: Json;
  ranked: Candidate[]; rejected: { agent_key: string; reason: string }[]; created_at: string;
}

export interface Preview { chosen: string | null; weights: Json; ranked: Candidate[]; rejected: { agent_key: string; reason: string }[] }

export interface Sample { name: string; size_bytes: number; rows: number; columns: string[]; synthetic: boolean }

export interface SampleBundle {
  name: string; title: string; objective: string; ground_truth: string[]; files: string[]; synthetic: boolean;
}

export interface ScenarioSummary {
  id: string; category: string; title: string; objective: string; planner: 'rule' | 'auto';
  bundles: string[]; dataset: string | null;
}

export interface Scenario extends ScenarioSummary {
  artifacts: Record<string, string>; dataset_csv: string | null; ground_truth: string[]; synthetic: boolean;
}

/** POST /scenarios/interpret: the model's reading of a typed request (always model-generated). */
export interface RequestInterpretation {
  findings_kind: 'model_generated'; request: string; scenario_id: string | null; scenario_title: string | null;
  objective: string; reason: string; rejected_scenario_id: string | null; model: string; latency_ms: number;
  disclaimer: string;
}

export interface Weights { capability: number; reliability: number; availability: number; performance: number }
