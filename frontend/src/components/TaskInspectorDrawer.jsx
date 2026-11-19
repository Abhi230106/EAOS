import React from 'react';
import { X, CheckCircle, Clock, Server, Layers, Code, AlertCircle } from 'lucide-react';

export default function TaskInspectorDrawer({ task, onClose }) {
  if (!task) return null;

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
    <div className="drawer-overlay" onClick={onClose}>
      <div className="drawer-content" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <span className="badge badge-info" style={{ marginBottom: '0.4rem' }}>{task.id}</span>
            <h3 style={{ fontSize: '1.2rem', fontWeight: 700, color: 'var(--text-primary)' }}>{task.name}</h3>
          </div>
          <button
            style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>

        <div style={{ fontSize: '0.9rem', color: 'var(--text-secondary)', lineHeight: 1.6 }}>
          {task.description}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', background: 'var(--bg-primary)', padding: '1rem', borderRadius: '6px', border: '1px solid var(--border-subtle)' }}>
          <div>
            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 600 }}>Execution Status</div>
            <div style={{ marginTop: '0.3rem' }}>{renderStatusBadge(task.status)}</div>
          </div>

          <div>
            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 600 }}>Assigned Agent</div>
            <div style={{ fontSize: '0.9rem', fontWeight: 600, color: 'var(--text-primary)', marginTop: '0.3rem' }}>
              {task.assigned_agent_name || 'Unassigned'}
            </div>
          </div>

          <div>
            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 600 }}>Start Time</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.825rem', color: 'var(--text-secondary)', marginTop: '0.3rem' }}>
              {task.start_time || 'N/A'}
            </div>
          </div>

          <div>
            <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 600 }}>End Time</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.825rem', color: 'var(--text-secondary)', marginTop: '0.3rem' }}>
              {task.end_time || 'N/A'}
            </div>
          </div>
        </div>

        <div>
          <div style={{ fontSize: '0.775rem', fontWeight: 700, color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
            Required Capabilities
          </div>
          <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
            {task.required_capabilities.map((cap, i) => (
              <span key={i} className="badge badge-info">{cap}</span>
            ))}
          </div>
        </div>

        <div>
          <div style={{ fontSize: '0.775rem', fontWeight: 700, color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
            Dependencies
          </div>
          <div>
            {task.dependencies && task.dependencies.length > 0 ? (
              task.dependencies.map((dep, i) => (
                <span key={i} className="badge badge-muted" style={{ marginRight: '0.4rem' }}>{dep}</span>
              ))
            ) : (
              <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>None (Root Task Node)</span>
            )}
          </div>
        </div>

        <div>
          <div style={{ fontSize: '0.775rem', fontWeight: 700, color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
            Task Output Payload
          </div>
          <pre className="json-view">
            {task.output ? JSON.stringify(task.output, null, 2) : 'No output payload generated yet.'}
          </pre>
        </div>

        <div style={{ marginTop: 'auto', display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn btn-secondary" onClick={onClose}>
            Close Inspector
          </button>
        </div>
      </div>
    </div>
  );
}
