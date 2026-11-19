import uuid
import time
import asyncio
from datetime import datetime
from typing import Dict, List, Optional, Any

from app.models.schemas import (
    Task, Workflow, AgentSelection, CandidateAgent,
    OrchestrateResponse
)
from app.planner.cognitive_planner import cognitive_planner, CognitivePlanner
from app.orchestration.task_graph import TaskGraph
from app.agents.registry import agent_registry, AgentRegistry
from app.capabilities.discovery import capability_discovery, CapabilityDiscovery
from app.context.shared_context import shared_context, SharedContext
from app.tools.fabric import tool_fabric, ToolFabric
from app.observability.tracer import execution_tracer, ExecutionTracer

class OrchestrationEngine:
    def __init__(
        self,
        planner: CognitivePlanner = cognitive_planner,
        registry: AgentRegistry = agent_registry,
        discovery: CapabilityDiscovery = capability_discovery,
        context: SharedContext = shared_context,
        tools: ToolFabric = tool_fabric,
        tracer: ExecutionTracer = execution_tracer
    ):
        self.planner = planner
        self.registry = registry
        self.discovery = discovery
        self.context = context
        self.tools = tools
        self.tracer = tracer

    async def execute_workflow(self, user_task: str, dataset_csv: Optional[str] = None) -> OrchestrateResponse:
        start_time_val = time.time()
        workflow_id = f"wf-{uuid.uuid4().hex[:8]}"
        created_at_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Step 1: Trace workflow initiation & DAG creation
        self.tracer.trace(
            workflow_id=workflow_id,
            event_type="WORKFLOW_CREATED",
            message=f"Created workflow instance {workflow_id} for objective: '{user_task}'"
        )

        # Step 2: Initialize Shared Context
        self.context.init_workflow(workflow_id, user_dataset=dataset_csv)

        # Step 3: Planning Layer - Construct Task DAG
        raw_tasks = self.planner.plan(user_task, dataset_csv)
        graph = TaskGraph()

        task_dict: Dict[str, Task] = {}
        for t in raw_tasks:
            graph.add_task(t)
            task_dict[t.id] = t
            self.context.register_task_workflow(t.id, workflow_id)

        # Validate DAG integrity & cycle detection
        graph.validate_dag()
        self.tracer.trace(
            workflow_id=workflow_id,
            event_type="TASK_GRAPH_CREATED",
            message=f"Validated DAG with {len(raw_tasks)} tasks. Topological execution ordering computed."
        )

        workflow = Workflow(
            id=workflow_id,
            user_task=user_task,
            tasks=task_dict,
            status="RUNNING",
            created_at=created_at_str
        )

        agent_selections: List[AgentSelection] = []

        # Step 5: Iterative ready task detection and concurrent execution loop
        while True:
            # Get ready tasks (all dependencies completed)
            ready_tasks = graph.get_ready_tasks()

            # Check if all tasks are completed
            all_completed = all(t.status == "COMPLETED" for t in graph.tasks.values())
            if all_completed:
                break

            # If no tasks are ready and not all completed, check for failure/deadlock
            if not ready_tasks:
                failed_tasks = [t for t in graph.tasks.values() if t.status == "FAILED"]
                if failed_tasks:
                    workflow.status = "FAILED"
                    self.tracer.trace(workflow_id, "WORKFLOW_FAILED", "Workflow execution failed due to task errors.")
                    break
                pending_count = sum(1 for t in graph.tasks.values() if t.status == "PENDING")
                if pending_count > 0:
                    workflow.status = "FAILED"
                    self.tracer.trace(workflow_id, "WORKFLOW_FAILED", "Deadlock detected in Task DAG.")
                    break
                break

            # Step 6: For each ready task: discover candidates, calculate scores, select best agent
            ready_tasks_to_run = []
            for task in ready_tasks:
                self.tracer.trace(
                    workflow_id=workflow_id,
                    event_type="TASK_READY",
                    task_id=task.id,
                    message=f"Task {task.id} ('{task.name}') dependencies satisfied. Status set to READY."
                )

                # Dynamic capability discovery
                self.tracer.trace(
                    workflow_id=workflow_id,
                    event_type="CAPABILITY_DISCOVERY",
                    task_id=task.id,
                    message=f"Querying Agent Registry for required capabilities: {task.required_capabilities}"
                )
                candidates = self.discovery.discover_candidates(task.required_capabilities)
                if not candidates:
                    raise RuntimeError(f"No suitable agent found for task '{task.name}' requiring capabilities {task.required_capabilities}")

                self.tracer.trace(
                    workflow_id=workflow_id,
                    event_type="AGENT_CANDIDATES_FOUND",
                    task_id=task.id,
                    message=f"Discovered {len(candidates)} candidate agents. Top score: {candidates[0].agent_name} ({candidates[0].final_score})"
                )

                selected_candidate = candidates[0]
                
                # Record agent selection event
                self.tracer.trace(
                    workflow_id=workflow_id,
                    event_type="AGENT_SELECTED",
                    task_id=task.id,
                    agent_id=selected_candidate.agent_id,
                    message=f"Selected agent '{selected_candidate.agent_name}' for task '{task.id}' (CapMatch: {selected_candidate.capability_match_score}, Score: {selected_candidate.final_score})",
                    metadata={"candidate_scores": [c.model_dump() for c in candidates]}
                )

                agent_selections.append(
                    AgentSelection(
                        task_id=task.id,
                        task_name=task.name,
                        selected_agent=selected_candidate,
                        candidate_scores=candidates
                    )
                )

                # Update task state
                task.status = "READY"
                task.assigned_agent_id = selected_candidate.agent_id
                task.assigned_agent_name = selected_candidate.agent_name

                # Retrieve actual agent object from registry
                agent_obj = self.registry.get_agent(selected_candidate.agent_id)
                if not agent_obj:
                    raise RuntimeError(f"Agent '{selected_candidate.agent_id}' not found in registry.")

                ready_tasks_to_run.append((task, agent_obj))

            # Step 7: CONCURRENT EXECUTION of independent ready tasks
            if len(ready_tasks_to_run) > 1:
                task_ids_str = ", ".join(t.id for t, _ in ready_tasks_to_run)
                self.tracer.trace(
                    workflow_id=workflow_id,
                    event_type="PARALLEL_EXECUTION_STARTED",
                    message=f"Launching concurrent parallel execution for tasks: [{task_ids_str}] via asyncio.gather"
                )

            coros = [
                self._execute_single_task(workflow_id, task, agent_obj, graph)
                for task, agent_obj in ready_tasks_to_run
            ]
            await asyncio.gather(*coros)

        # Step 8: Finalize Workflow
        if workflow.status != "FAILED":
            workflow.status = "COMPLETED"
            workflow.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.tracer.trace(workflow_id, "WORKFLOW_COMPLETED", "All Task DAG stages successfully executed.")

        end_time_val = time.time()
        elapsed_sec = round(end_time_val - start_time_val, 3)

        traces = self.tracer.get_traces(workflow_id)
        final_ctx = self.context.get_workflow_state(workflow_id)

        return OrchestrateResponse(
            workflow_id=workflow_id,
            workflow=workflow,
            agent_selections=agent_selections,
            traces=traces,
            final_context=final_ctx,
            total_execution_time_sec=elapsed_sec
        )

    async def _execute_single_task(self, workflow_id: str, task: Task, agent_obj: Any, graph: TaskGraph) -> None:
        task.status = "RUNNING"
        task.start_time = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        t_start = time.time()

        if hasattr(agent_obj, "set_busy"):
            agent_obj.set_busy()

        self.tracer.trace(
            workflow_id=workflow_id,
            event_type="TASK_STARTED",
            task_id=task.id,
            agent_id=agent_obj.id,
            message=f"Task {task.id} ('{task.name}') started execution on Agent '{agent_obj.name}'."
        )

        try:
            # Simulate non-blocking asynchronous execution slice to demonstrate clean micro-concurrency
            await asyncio.sleep(0.4)

            # Agent executes task using shared context, tools, and tracer
            result = await agent_obj.execute(task, self.context, self.tracer, self.tools)

            elapsed_sec = round(time.time() - t_start, 3)
            if hasattr(agent_obj, "record_execution_result"):
                agent_obj.record_execution_result(success=True, execution_time_sec=elapsed_sec)

            # Store result in Shared Execution Context
            self.context.set_task_output(workflow_id, task.id, result)
            self.tracer.trace(
                workflow_id=workflow_id,
                event_type="CONTEXT_UPDATED",
                task_id=task.id,
                message=f"Shared Context updated with output payload from task {task.id} ('{task.name}')"
            )

            # Mark task completed in graph
            graph.mark_completed(task.id, result)
            task.status = "COMPLETED"
            task.end_time = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            task.output = result

            self.tracer.trace(
                workflow_id=workflow_id,
                event_type="TASK_COMPLETED",
                task_id=task.id,
                agent_id=agent_obj.id,
                message=f"Task {task.id} ('{task.name}') completed successfully by Agent '{agent_obj.name}' ({elapsed_sec}s)."
            )

        except Exception as e:
            elapsed_sec = round(time.time() - t_start, 3)
            if hasattr(agent_obj, "record_execution_result"):
                agent_obj.record_execution_result(success=False, execution_time_sec=elapsed_sec)
                
            error_msg = str(e)
            graph.mark_failed(task.id, error_msg)
            task.status = "FAILED"
            task.error = error_msg
            self.tracer.trace(
                workflow_id=workflow_id,
                event_type="TASK_FAILED",
                task_id=task.id,
                agent_id=agent_obj.id,
                message=f"Task {task.id} failed: {error_msg}"
            )
        finally:
            if hasattr(agent_obj, "set_online"):
                agent_obj.set_online()

# Global Orchestration Engine instance
orchestration_engine = OrchestrationEngine()
