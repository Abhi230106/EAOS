import React, { useState } from 'react';
import { Layers, Server, Zap } from 'lucide-react';
import TaskInspectorDrawer from './TaskInspectorDrawer';

export default function WorkflowGraphView({ workflow }) {
  const [selectedTask, setSelectedTask] = useState(null);

  if (!workflow || !workflow.tasks || Object.keys(workflow.tasks).length === 0) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <Layers size={18} />
            Directed Acyclic Graph (DAG) Execution Workflow
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem', fontSize: '0.9rem' }}>
          No workflow currently active. Submit a natural-language objective above to construct and execute the Task DAG.
        </div>
      </div>
    );
  }

  const tasksObj = workflow.tasks;
  const taskList = Object.values(tasksObj);

  // Compute depth level for each task in the DAG
  const levelMap = {};
  const computeLevel = (task) => {
    if (levelMap[task.id] !== undefined) return levelMap[task.id];
    if (!task.dependencies || task.dependencies.length === 0) {
      levelMap[task.id] = 0;
      return 0;
    }
    let maxDepLevel = 0;
    task.dependencies.forEach((depId) => {
      const depTask = tasksObj[depId];
      if (depTask) {
        maxDepLevel = Math.max(maxDepLevel, computeLevel(depTask) + 1);
      }
    });
    levelMap[task.id] = maxDepLevel;
    return maxDepLevel;
  };

  taskList.forEach(computeLevel);

  // Group tasks by level index
  const levels = [];
  taskList.forEach((task) => {
    const lvl = levelMap[task.id] || 0;
    if (!levels[lvl]) levels[lvl] = [];
    levels[lvl].push(task);
  });

  const renderStatusBadge = (status) => {
    switch (status) {
      case 'COMPLETED':
        return <span className="badge badge-success">COMPLETED</span>;
      case 'RUNNING':
        return <span className="badge badge-warning spin">RUNNING</span>;
      case 'READY':
        return <span className="badge badge-info">READY</span>;
      case 'FAILED':
        return <span className="badge badge-error">FAILED</span>;
      default:
        return <span className="badge badge-muted">PENDING</span>;
    }
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Layers size={18} />
          Directed Acyclic Graph (DAG) Execution Workflow ({taskList.length} Dynamic Stages)
        </div>
        <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
          ID: <strong style={{ color: 'var(--accent-primary)' }}>{workflow.id}</strong> | Status: <strong style={{ color: 'var(--status-success)' }}>{workflow.status}</strong>
        </div>
      </div>

      <div className="dag-wrapper">
        {levels.map((levelTasks, lvlIdx) => (
          <React.Fragment key={lvlIdx}>
            {lvlIdx > 0 && <div className="dag-connector-line" />}

            {levelTasks.length > 1 && (
              <div className="parallel-indicator">
                <Zap size={13} style={{ verticalAlign: 'middle', marginRight: '4px' }} />
                CONCURRENT PARALLEL BRANCH ({levelTasks.map((t) => t.id).join(' || ')})
              </div>
            )}

            <div className="dag-level">
              {levelTasks.map((task) => (
                <div key={task.id} className="dag-node" onClick={() => setSelectedTask(task)}>
                  <div className="dag-node-header">
                    <span className="dag-node-id">{task.id}</span>
                    {renderStatusBadge(task.status)}
                  </div>
                  <div className="dag-node-title">{task.name}</div>
                  <div className="dag-node-agent">
                    <Server size={13} /> {task.assigned_agent_name || (task.required_capabilities ? task.required_capabilities.join(', ') : 'Pending Selection')}
                  </div>
                </div>
              ))}
            </div>
          </React.Fragment>
        ))}
      </div>

      <TaskInspectorDrawer
        task={selectedTask}
        onClose={() => setSelectedTask(null)}
      />
    </div>
  );
}

