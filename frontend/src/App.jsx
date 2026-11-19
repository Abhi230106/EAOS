import React, { useState, useEffect } from 'react';
import Header from './components/Header';
import HeroOverview from './components/HeroOverview';
import TaskSubmission from './components/TaskSubmission';
import WorkflowGraphView from './components/WorkflowGraphView';
import AgentRegistryView from './components/AgentRegistryView';
import AgentSelectionView from './components/AgentSelectionView';
import CapabilityDiscoveryView from './components/CapabilityDiscoveryView';
import ExecutionTraceView from './components/ExecutionTraceView';
import SharedContextView from './components/SharedContextView';
import FinalResultView from './components/FinalResultView';

import {
  fetchHealth,
  fetchAgents,
  createAgent,
  removeAgent,
  runOrchestration,
  clearWorkflowTraces,
  deleteTraceItem,
} from './api';

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [backendConnected, setBackendConnected] = useState(false);
  const [agents, setAgents] = useState([]);
  const [workflow, setWorkflow] = useState(null);
  const [agentSelections, setAgentSelections] = useState([]);
  const [traces, setTraces] = useState([]);
  const [finalContext, setFinalContext] = useState(null);
  const [isRunning, setIsRunning] = useState(false);

  useEffect(() => {
    loadHealthAndAgents();
    const interval = setInterval(loadHealthAndAgents, 4000);
    return () => clearInterval(interval);
  }, []);

  const loadHealthAndAgents = async () => {
    try {
      await fetchHealth();
      setBackendConnected(true);
      const agentList = await fetchAgents();
      setAgents(agentList);
    } catch (err) {
      setBackendConnected(false);
    }
  };

  const handleRegisterAgent = async (agentData) => {
    try {
      await createAgent(agentData);
      await loadHealthAndAgents();
    } catch (err) {
      alert(`Registration Failed: ${err.message}`);
    }
  };

  const handleDeleteAgent = async (agentId) => {
    try {
      await removeAgent(agentId);
      await loadHealthAndAgents();
    } catch (err) {
      alert(`Deletion Failed: ${err.message}`);
    }
  };

  const handleRunWorkflow = async (userTask, datasetCsv) => {
    setIsRunning(true);
    try {
      const res = await runOrchestration(userTask, datasetCsv);
      setWorkflow(res.workflow);
      setAgentSelections(res.agent_selections);
      setTraces(res.traces);
      setFinalContext(res.final_context);
      await loadHealthAndAgents();
    } catch (err) {
      alert(`Workflow Execution Error: ${err.message}`);
    } finally {
      setIsRunning(false);
    }
  };

  const handleClearAllTraces = async () => {
    if (workflow && workflow.id) {
      try {
        await clearWorkflowTraces(workflow.id);
      } catch (err) {
        console.error(err);
      }
    }
    setTraces([]);
  };

  const handleDeleteTraceItem = async (traceId) => {
    if (workflow && workflow.id) {
      try {
        await deleteTraceItem(workflow.id, traceId);
      } catch (err) {
        console.error(err);
      }
    }
    setTraces((prev) => prev.filter((t) => t.id !== traceId));
  };

  return (
    <div className="app-container">
      <Header
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        backendConnected={backendConnected}
      />

      {/* Overview Tab */}
      {activeTab === 'overview' && (
        <>
          <HeroOverview
            onRunWorkflowClick={() => setActiveTab('workflows')}
            onExploreAgentsClick={() => setActiveTab('agents')}
          />
          <TaskSubmission onSubmit={handleRunWorkflow} isRunning={isRunning} />
          <WorkflowGraphView workflow={workflow} />
          <div className="grid-2col">
            <AgentSelectionView agentSelections={agentSelections} />
            <ExecutionTraceView
              traces={traces}
              onClearAllTraces={handleClearAllTraces}
              onDeleteTraceItem={handleDeleteTraceItem}
            />
          </div>
          <FinalResultView finalContext={finalContext} />
          <AgentRegistryView
            agents={agents}
            onRegisterAgent={handleRegisterAgent}
            onDeleteAgent={handleDeleteAgent}
          />
        </>
      )}

      {/* Workflows Tab */}
      {activeTab === 'workflows' && (
        <>
          <TaskSubmission onSubmit={handleRunWorkflow} isRunning={isRunning} />
          <WorkflowGraphView workflow={workflow} />
          <AgentSelectionView agentSelections={agentSelections} />
          <FinalResultView finalContext={finalContext} />
        </>
      )}

      {/* Agents Tab */}
      {activeTab === 'agents' && (
        <AgentRegistryView
          agents={agents}
          onRegisterAgent={handleRegisterAgent}
          onDeleteAgent={handleDeleteAgent}
        />
      )}

      {/* Capabilities Tab */}
      {activeTab === 'capabilities' && (
        <CapabilityDiscoveryView agents={agents} />
      )}

      {/* Context Tab */}
      {activeTab === 'context' && (
        <SharedContextView finalContext={finalContext} />
      )}

      {/* Observability Tab */}
      {activeTab === 'observability' && (
        <ExecutionTraceView
          traces={traces}
          onClearAllTraces={handleClearAllTraces}
          onDeleteTraceItem={handleDeleteTraceItem}
        />
      )}
    </div>
  );
}
