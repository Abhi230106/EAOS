import pytest
import asyncio
from app.models.schemas import Task
from app.agents.base import BaseAgent
from app.agents.registry import AgentRegistry
from app.agents.initial_agents import (
    DataAnalystAgent, AnomalyDetectionAgent, StatisticalAnalysisAgent,
    VerificationAgent, RiskAnalysisAgent, ReportAgent, GenericCustomAgent
)
from app.capabilities.discovery import CapabilityDiscovery
from app.orchestration.task_graph import TaskGraph
from app.context.shared_context import SharedContext
from app.observability.tracer import ExecutionTracer
from app.tools.fabric import ToolFabric
from app.orchestration.engine import OrchestrationEngine
from app.planner.cognitive_planner import CognitivePlanner

def test_agent_registration():
    registry = AgentRegistry()
    agent = DataAnalystAgent()
    registry.register_agent(agent)
    
    assert registry.get_agent("agent-data-analyst") is not None
    assert len(registry.list_agents()) == 1
    assert registry.get_agent("agent-data-analyst").name == "Data Analyst Agent"
    
    removed = registry.remove_agent("agent-data-analyst")
    assert removed is True
    assert len(registry.list_agents()) == 0

def test_capability_discovery_and_selection_scoring():
    registry = AgentRegistry()
    a1 = GenericCustomAgent(
        agent_id="a1", name="Agent One", description="Data analyst",
        capabilities=["dataset_analysis", "statistics"], reliability=0.98, availability=1.0, performance=0.95
    )
    a2 = GenericCustomAgent(
        agent_id="a2", name="Agent Two", description="General researcher",
        capabilities=["research"], reliability=0.80, availability=1.0, performance=0.80
    )
    registry.register_agent(a1)
    registry.register_agent(a2)

    discovery = CapabilityDiscovery(registry=registry, weight_cap=0.40, weight_rel=0.25, weight_avail=0.15, weight_perf=0.20)
    candidates = discovery.discover_candidates(["dataset_analysis"])
    
    assert len(candidates) == 2
    top = candidates[0]
    assert top.agent_id == "a1"
    assert top.capability_match_score == 1.0
    # Score calculation: 0.40*1.0 + 0.25*0.98 + 0.15*1.0 + 0.20*0.95 = 0.40 + 0.245 + 0.15 + 0.19 = 0.985
    assert abs(top.final_score - 0.985) < 0.001

def test_dag_construction_and_cycle_detection():
    graph = TaskGraph()
    t1 = Task(id="T1", name="Task 1", description="", required_capabilities=["cap1"], dependencies=[])
    t2 = Task(id="T2", name="Task 2", description="", required_capabilities=["cap2"], dependencies=["T1"])
    t3 = Task(id="T3", name="Task 3", description="", required_capabilities=["cap3"], dependencies=["T2"])
    
    graph.add_task(t1)
    graph.add_task(t2)
    graph.add_task(t3)
    
    assert graph.validate_dag() is True
    assert graph.cycle_detection() is False
    
    # Introduce cycle T1 depends on T3
    graph.add_dependency("T1", "T3")
    assert graph.cycle_detection() is True
    with pytest.raises(ValueError, match="Cyclic dependency"):
        graph.validate_dag()

def test_dependency_resolution():
    graph = TaskGraph()
    t1 = Task(id="T1", name="Task 1", description="", required_capabilities=["cap1"], dependencies=[])
    t2 = Task(id="T2", name="Task 2", description="", required_capabilities=["cap2"], dependencies=["T1"])
    
    graph.add_task(t1)
    graph.add_task(t2)
    
    # T1 should be ready immediately, T2 is pending
    ready = graph.get_ready_tasks()
    assert len(ready) == 1
    assert ready[0].id == "T1"
    
    graph.mark_completed("T1", {"res": "ok"})
    ready_after = graph.get_ready_tasks()
    assert len(ready_after) == 1
    assert ready_after[0].id == "T2"

def test_shared_context_and_agent_execution():
    async def _run():
        context = SharedContext()
        tracer = ExecutionTracer()
        tools = ToolFabric()
        
        wf_id = "test-wf-001"
        context.init_workflow(wf_id, user_dataset="col1,col2\n10,20\n30,40\n")
        
        t1 = Task(id="T1", name="Dataset Analysis", description="", required_capabilities=["dataset_analysis"])
        context.register_task_workflow("T1", wf_id)
        
        agent = DataAnalystAgent()
        output = await agent.execute(t1, context, tracer, tools)
        
        assert output["rows"] == 2
        assert "statistics" in output
        assert agent.execution_count == 1
    
    asyncio.run(_run())

def test_full_workflow_orchestration():
    async def _run():
        registry = AgentRegistry()
        registry.register_agent(DataAnalystAgent())
        registry.register_agent(AnomalyDetectionAgent())
        registry.register_agent(StatisticalAnalysisAgent())
        registry.register_agent(VerificationAgent())
        registry.register_agent(RiskAnalysisAgent())
        registry.register_agent(ReportAgent())
        
        engine = OrchestrationEngine(
            planner=CognitivePlanner(),
            registry=registry,
            discovery=CapabilityDiscovery(registry=registry),
            context=SharedContext(),
            tools=ToolFabric(),
            tracer=ExecutionTracer()
        )
        
        res = await engine.execute_workflow("Analyze the provided dataset, identify anomalies, verify the findings and generate an executive report.")
        assert res.workflow.status == "COMPLETED"
        assert len(res.workflow.tasks) >= 4
        assert res.workflow.tasks["T1"].status == "COMPLETED"
        last_task_id = f"T{len(res.workflow.tasks)}"
        assert res.workflow.tasks[last_task_id].status == "COMPLETED"
        assert len(res.traces) > 0

    asyncio.run(_run())
