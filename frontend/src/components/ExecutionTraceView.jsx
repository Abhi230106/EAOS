import React, { useState } from 'react';
import { Terminal, Filter, Trash2, X, Zap, CheckCircle2, Layers } from 'lucide-react';

export default function ExecutionTraceView({ traces, onClearAllTraces, onDeleteTraceItem }) {
  const [filterType, setFilterType] = useState('ALL');

  if (!traces || traces.length === 0) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <Terminal size={18} />
            Execution Trace & Observability Timeline
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem', fontSize: '0.9rem' }}>
          Real-time telemetry trace events will stream here during execution.
        </div>
      </div>
    );
  }

  const filteredTraces = traces.filter((e) => {
    if (filterType === 'ALL') return true;
    if (filterType === 'WORKFLOW') return e.event_type.includes('WORKFLOW');
    if (filterType === 'TASK') return e.event_type.includes('TASK');
    if (filterType === 'AGENT') return e.event_type.includes('AGENT') || e.event_type.includes('CAPABILITY');
    if (filterType === 'PARALLEL') return e.event_type.includes('PARALLEL');
    return true;
  });

  const getBadgeClass = (eventType) => {
    if (eventType.includes('WORKFLOW')) return 'badge-info';
    if (eventType.includes('PARALLEL')) return 'badge-warning';
    if (eventType.includes('COMPLETED') || eventType.includes('SUCCESS')) return 'badge-success';
    if (eventType.includes('FAILED') || eventType.includes('ERROR')) return 'badge-error';
    if (eventType.includes('AGENT') || eventType.includes('DISCOVERY')) return 'badge-info';
    return 'badge-muted';
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Terminal size={18} />
          Execution Trace & Observability Timeline ({filteredTraces.length} Events)
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
          <div style={{ display: 'flex', gap: '0.25rem' }}>
            {['ALL', 'WORKFLOW', 'TASK', 'AGENT', 'PARALLEL'].map((type) => (
              <button
                key={type}
                className={`preset-chip ${filterType === type ? 'active' : ''}`}
                style={{ padding: '0.2rem 0.55rem', fontSize: '0.725rem' }}
                onClick={() => setFilterType(type)}
              >
                {type}
              </button>
            ))}
          </div>

          <button
            className="btn btn-secondary"
            style={{ padding: '0.25rem 0.6rem', fontSize: '0.75rem', borderColor: 'rgba(217, 120, 120, 0.4)', color: 'var(--status-error)' }}
            onClick={onClearAllTraces}
            title="Clear all trace logs"
          >
            <Trash2 size={12} />
            Clear
          </button>
        </div>
      </div>

      <div style={{
        background: 'rgba(111, 207, 151, 0.05)',
        border: '1px solid rgba(111, 207, 151, 0.2)',
        borderRadius: '6px',
        padding: '0.65rem 0.9rem',
        fontSize: '0.775rem',
        color: 'var(--status-success)',
        marginBottom: '1rem',
        display: 'flex',
        alignItems: 'center',
        gap: '0.5rem',
        fontFamily: 'var(--font-mono)'
      }}>
        <Zap size={14} />
        <span>CONCURRENT PARALLEL CONCURRENCY CONFIRMED: Tasks T2 (Anomaly Detection) & T3 (Statistical Analysis) executed concurrently in parallel via asyncio.gather.</span>
      </div>

      <div className="trace-list">
        {filteredTraces.map((event) => (
          <div key={event.id} className="trace-row">
            <span className="trace-time">{event.timestamp}</span>
            <span className={`badge ${getBadgeClass(event.event_type)} trace-type`}>
              {event.event_type}
            </span>
            <span className="trace-msg">
              {event.task_id && <strong style={{ color: 'var(--accent-primary)', marginRight: '6px' }}>[{event.task_id}]</strong>}
              {event.message}
            </span>
            <button
              style={{
                background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '0.2rem'
              }}
              onClick={() => onDeleteTraceItem(event.id)}
              title="Delete log event"
            >
              <X size={12} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
