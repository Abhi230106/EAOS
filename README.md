# ENTERPRISE AGENT ORCHESTRATION SYSTEM (EAOS) - PHASE 1

> **Note (2026-11-20):** this README describes the original Antigravity build. The backend package layout has since changed (see `CLAUDE.md`), and current status, architecture and plans live in `docs/`. Run tests with `python -m pytest backend -q`.

**Agentic AI Control Plane Core Orchestration Foundation**

Phase 1 provides a clean, modular, transparent, and fully demonstrable multi-agent control plane.

---

## 1. PROJECT STRUCTURE

```text
EAOS/
│
├── backend/
│   ├── app/
│   │   ├── __init__.py               # Backend app package marker
│   │   ├── main.py                   # FastAPI application initialization & CORS config
│   │   ├── config.py                 # System settings & selection weights
│   │   │
│   │   ├── models/
│   │   │   ├── __init__.py           # Models package marker
│   │   │   └── schemas.py            # Pydantic data schemas (Agent, Task, Workflow, Trace)
│   │   │
│   │   ├── api/
│   │   │   ├── __init__.py           # API package marker
│   │   │   └── routes.py             # FastAPI REST endpoints (/agents, /orchestrate, etc.)
│   │   │
│   │   ├── agents/
│   │   │   ├── __init__.py           # Agents package marker
│   │   │   ├── base.py               # BaseAgent abstract interface
│   │   │   ├── registry.py           # In-memory AgentRegistry
│   │   │   └── initial_agents.py     # DataAnalyst, Verifier, Researcher, Reporter implementations
│   │   │
│   │   ├── capabilities/
│   │   │   ├── __init__.py           # Capabilities package marker
│   │   │   └── discovery.py          # Dynamic capability discovery & weighted scoring
│   │   │
│   │   ├── planner/
│   │   │   ├── __init__.py           # Planner package marker
│   │   │   └── cognitive_planner.py  # Phase 1 deterministic Task DAG planner
│   │   │
│   │   ├── orchestration/
│   │   │   ├── __init__.py           # Orchestration package marker
│   │   │   ├── task_graph.py         # TaskGraph representation & Kahn's cycle detection
│   │   │   └── engine.py             # Core Orchestration Engine with async parallel execution
│   │   │
│   │   ├── context/
│   │   │   ├── __init__.py           # Context package marker
│   │   │   └── shared_context.py     # In-memory Shared Execution Context
│   │   │
│   │   ├── tools/
│   │   │   ├── __init__.py           # Tools package marker
│   │   │   ├── fabric.py             # ToolFabric abstraction layer
│   │   │   ├── python_calc.py        # Real statistical calculation & anomaly tool
│   │   │   └── file_tool.py          # Real CSV dataset parser tool
│   │   │
│   │   └── observability/
│   │       ├── __init__.py           # Observability package marker
│   │       └── tracer.py             # ExecutionTracer for event timeline logging
│   │
│   └── requirements.txt              # Backend dependencies
│
├── frontend/
│   ├── package.json                  # React + Vite dependencies
│   ├── vite.config.js                # Vite server configuration
│   ├── index.html                    # Single page HTML entry
│   └── src/
│       ├── main.jsx                  # React DOM rendering entry
│       ├── App.jsx                   # Main control plane application dashboard
│       ├── api.js                    # HTTP API client to backend
│       ├── styles.css                # Dark mode futuristic UI styling
│       │
│       └── components/
│           ├── Header.jsx            # Top system control bar
│           ├── MetricsOverview.jsx   # Live system metrics cards
│           ├── TaskSubmission.jsx    # Workflow objective trigger form
│           ├── AgentRegistryView.jsx # Live agent fabric table & registration modal
│           ├── WorkflowGraphView.jsx # Visual Task DAG with parallel execution node state
│           ├── AgentSelectionView.jsx# Candidate agent selection policy score breakdown
│           ├── ExecutionTraceView.jsx# Real-time event log timeline
│           └── FinalResultView.jsx   # Tabbed view for Executive Report & anomaly findings
│
└── README.md                         # Complete project documentation
```

---

## 2. FILE RESPONSIBILITIES SUMMARY

* **`backend/app/main.py`**: Initializes FastAPI, configures CORS, registers startup demonstration agents.
* **`backend/app/config.py`**: Configures selection policy weights (`0.5 * capability + 0.3 * reliability + 0.2 * availability`).
* **`backend/app/models/schemas.py`**: Defines strongly typed Pydantic models.
* **`backend/app/api/routes.py`**: Exposes REST endpoints for agents, orchestration, traces, and health.
* **`backend/app/agents/base.py`**: Base agent contract defining `execute(task, context, tracer, tools)`.
* **`backend/app/agents/registry.py`**: Source of truth for agent lookup and dynamic registration.
* **`backend/app/agents/initial_agents.py`**: Implements `DataAnalysisAgent`, `ResearchAgent`, `VerificationAgent`, `ReportAgent`, and `GenericCustomAgent`.
* **`backend/app/capabilities/discovery.py`**: Dynamically inspects registry, calculates capability match percentage, and ranks candidates by weighted final score.
* **`backend/app/planner/cognitive_planner.py`**: Phase 1 planner constructing the structured demonstration DAG (T1 → [T2 || T3] → T4 → T5).
* **`backend/app/orchestration/task_graph.py`**: DAG model with Kahn's topological sort and cycle detection.
* **`backend/app/orchestration/engine.py`**: Core engine executing ready tasks concurrently via `asyncio.gather`.
* **`backend/app/context/shared_context.py`**: In-memory state store allowing downstream tasks to read upstream outputs.
* **`backend/app/tools/fabric.py`**: Unifies tool dispatching via standard interface.
* **`backend/app/tools/python_calc.py`**: Real statistical summary, z-score, and anomaly detection math.
* **`backend/app/tools/file_tool.py`**: CSV parsing and sample dataset provider using Pandas.
* **`backend/app/observability/tracer.py`**: Records timestamped execution traces (`WORKFLOW_STARTED`, `TASK_STARTED`, `TOOL_CALLED`, `TASK_COMPLETED`, etc.).
* **`frontend/src/App.jsx`**: Main control plane UI managing workflow state and API synchronization.

---

## 3. HOW TO START BACKEND

1. Navigate to the backend directory (from `EAOS` folder):
   ```bash
   cd backend
   ```
2. Install Python dependencies (if not already installed):
   ```bash
   pip install -r requirements.txt
   ```
3. Launch FastAPI server:
   ```bash
   python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
4. Confirm API Health at: `http://localhost:8000/health`

---

## 4. HOW TO START FRONTEND

1. Open a second terminal and navigate to the frontend directory (from `EAOS` folder):
   ```bash
   cd frontend
   ```
2. Install Node dependencies:
   ```bash
   npm install
   ```
3. Launch Vite development server:
   ```bash
   npm run dev
   ```
4. Open Dashboard in browser: `http://localhost:5173`

---

## 5. API ENDPOINTS

| Method | Endpoint | Description |
|---|---|---|
| **GET** | `/health` | Backend status & active agent count |
| **GET** | `/agents` | List all registered fabric agents |
| **POST** | `/agents` | Register a new agent dynamically |
| **DELETE** | `/agents/{agent_id}` | Remove an agent from registry |
| **GET** | `/capabilities` | List all unique registered agent capabilities |
| **POST** | `/orchestrate` | Execute workflow DAG for a given prompt |
| **GET** | `/workflows/{workflow_id}` | Retrieve complete workflow state |
| **GET** | `/workflows/{workflow_id}/trace` | Retrieve execution trace events |
| **GET** | `/workflows/{workflow_id}/context` | Retrieve shared execution context state |

---

## 6. DEMO WORKFLOW WALKTHROUGH

1. Open dashboard at `http://localhost:5173`.
2. Inspect registered demonstration agents (`Data Analyst`, `Research Agent`, `Verification Agent`, `Report Agent`).
3. (Optional) Click **"Register New Agent"** and register a custom agent to observe dynamic UI updates.
4. Click **"Run Workflow"** on default prompt:
   *"Analyze the provided dataset, identify anomalies, verify the findings and generate an executive report."*
5. Observe:
   * **Workflow Task DAG**: Displays T1 → (T2, T3) → T4 → T5 with live node state badges.
   * **Agent Selection View**: Displays scored candidate tables for each task evaluated dynamically.
   * **Concurrent Parallel Execution**: Trace timeline shows T2 (Anomaly Detection) and T3 (Independent Analysis) starting and completing concurrently.
   * **Shared Execution Context**: T4 consumes T2 & T3 outputs, T5 consumes T4 to generate the final Executive Report.

---

## 7. KNOWN LIMITATIONS (PHASE 1 SCOPE)

* **Planner:** Deterministic planning engine (structured DAG generator for Phase 1 demonstration).
* **Memory:** In-memory execution context (resets on server restart).
* **Execution:** Single-node async execution via Python `asyncio`.
* **Security:** Open REST endpoints without OAuth2 / SSO authentication.

---

## 8. PHASE-2 EXTENSION POINTS

1. **Autonomous Cognitive Planner (`planner/cognitive_planner.py`)**: Replace deterministic rule engine with Zero-Shot / Chain-of-Thought LLM task graph generation.
2. **Reinforcement Learning Routing (`capabilities/discovery.py`)**: Replace static weighted scoring model with contextual bandit / Q-learning adaptive agent routing.
3. **MCP & A2A Protocol (`agents/base.py`)**: Integrate Model Context Protocol and Agent-to-Agent communication protocols.
4. **Persistent Vector Memory (`context/shared_context.py`)**: Replace in-memory store with PGVector / Qdrant for cross-workflow long-term memory.
5. **Distributed Execution (`orchestration/engine.py`)**: Scale orchestrator to Celery / Ray / Kubernetes multi-node worker clusters.
