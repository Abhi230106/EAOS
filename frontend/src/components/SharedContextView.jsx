import React, { useState, useEffect } from 'react';
import { FileText, ArrowRight } from 'lucide-react';

export default function SharedContextView({ finalContext }) {
  const [selectedTaskId, setSelectedTaskId] = useState('T1');

  const taskOutputs = finalContext?.task_outputs || {};
  const availableTaskIds = Object.keys(taskOutputs);

  useEffect(() => {
    if (availableTaskIds.length > 0 && !availableTaskIds.includes(selectedTaskId)) {
      setSelectedTaskId(availableTaskIds[0]);
    }
  }, [finalContext, availableTaskIds, selectedTaskId]);

  if (!finalContext || !finalContext.task_outputs || availableTaskIds.length === 0) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <FileText size={18} />
            Shared Execution Context & Parent Output Propagation
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem', fontSize: '0.9rem' }}>
          Shared context state and output propagation will populate upon workflow execution.
        </div>
      </div>
    );
  }

  const propagationSteps = availableTaskIds.map((tId) => {
    const payload = taskOutputs[tId] || {};
    return {
      id: tId,
      name: `${tId}: ${payload.task_name || 'Task Execution'}`,
      summary: payload.summary || 'Output stored in Shared Context.',
      keys: Object.keys(payload).filter((k) => k !== 'task_name' && k !== 'summary')
    };
  });

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <FileText size={18} />
          Shared Execution Context & Parent Output Propagation Flow
        </div>
        <span className="badge badge-info">ISOLATED WORKFLOW STORE</span>
      </div>

      <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1.25rem', lineHeight: 1.6 }}>
        The Shared Execution Context decouples task communication through an explicit context abstraction. Upstream task outputs are registered in the store and consumed as structured inputs by downstream dependency nodes.
      </div>

      {/* Visual Context Propagation Chain */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'flex-start',
        gap: '0.5rem',
        padding: '1rem',
        background: 'var(--bg-primary)',
        border: '1px solid var(--border-subtle)',
        borderRadius: '6px',
        overflowX: 'auto',
        marginBottom: '1.5rem'
      }}>
        {propagationSteps.map((step, idx) => (
          <React.Fragment key={step.id}>
            <div
              style={{
                padding: '0.75rem 1rem',
                background: selectedTaskId === step.id ? 'var(--bg-elevated)' : 'var(--bg-surface)',
                border: `1px solid ${selectedTaskId === step.id ? 'var(--accent-primary)' : 'var(--border-subtle)'}`,
                borderRadius: '6px',
                cursor: 'pointer',
                minWidth: '180px',
                flexShrink: 0
              }}
              onClick={() => setSelectedTaskId(step.id)}
            >
              <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--accent-primary)', marginBottom: '0.2rem' }}>
                {step.name}
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                {step.summary}
              </div>
            </div>

            {idx < propagationSteps.length - 1 && (
              <ArrowRight size={16} style={{ color: 'var(--accent-secondary)', flexShrink: 0 }} />
            )}
          </React.Fragment>
        ))}
      </div>

      {/* Task Output Inspector */}
      <div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.6rem' }}>
          <div style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)' }}>
            Inspecting Shared Context State Payload for Task: <span style={{ color: 'var(--accent-primary)', fontFamily: 'var(--font-mono)' }}>{selectedTaskId}</span>
          </div>
          <div style={{ display: 'flex', gap: '0.3rem', flexWrap: 'wrap' }}>
            {availableTaskIds.map((tId) => (
              <button
                key={tId}
                className={`preset-chip ${selectedTaskId === tId ? 'active' : ''}`}
                style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                onClick={() => setSelectedTaskId(tId)}
              >
                {tId}
              </button>
            ))}
          </div>
        </div>

        <pre className="json-view">
          {taskOutputs[selectedTaskId]
            ? JSON.stringify(taskOutputs[selectedTaskId], null, 2)
            : `No output stored in Shared Context for task ${selectedTaskId}.`}
        </pre>
      </div>
    </div>
  );
}

