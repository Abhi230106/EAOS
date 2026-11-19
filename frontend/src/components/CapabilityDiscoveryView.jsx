import React from 'react';
import { Shield, Search, ArrowRight, Server, CheckCircle } from 'lucide-react';

export default function CapabilityDiscoveryView({ agents }) {
  if (!agents || agents.length === 0) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <Shield size={18} />
            Dynamic Capability Discovery Engine
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem' }}>
          No registered agents found in capability registry.
        </div>
      </div>
    );
  }

  // Aggregate all capabilities declared across agents in registry
  const capMap = {};
  agents.forEach((agent) => {
    agent.capabilities.forEach((cap) => {
      if (!capMap[cap]) capMap[cap] = [];
      capMap[cap].push(agent);
    });
  });

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Shield size={18} />
          Dynamic Capability Discovery Engine (Registry Capabilities Index)
        </div>
        <span className="badge badge-info">{Object.keys(capMap).length} UNIQUE CAPABILITIES</span>
      </div>

      <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1.25rem', lineHeight: 1.6 }}>
        The capability discovery layer decouples hardcoded task-agent bindings. When a task specifies required capabilities (e.g. <code>anomaly_detection</code>, <code>dataset_analysis</code>), the system queries the central registry to dynamically discover all qualified candidate agents.
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(360px, 1fr))', gap: '1rem' }}>
        {Object.entries(capMap).map(([capName, matchingAgents]) => (
          <div
            key={capName}
            style={{
              background: 'var(--bg-primary)',
              border: '1px solid var(--border-subtle)',
              borderRadius: '6px',
              padding: '1rem',
              display: 'flex',
              flexDirection: 'column',
              gap: '0.75rem'
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span className="badge badge-info" style={{ fontSize: '0.8rem' }}>
                <Search size={12} style={{ verticalAlign: 'middle', marginRight: '4px' }} />
                {capName}
              </span>
              <span className="badge badge-muted">{matchingAgents.length} Qualified Agents</span>
            </div>

            <div style={{ fontSize: '0.775rem', color: 'var(--text-muted)', textTransform: 'uppercase', fontWeight: 600 }}>
              Matching Registry Candidates
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
              {matchingAgents.map((agent) => (
                <div
                  key={agent.id}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '0.45rem 0.75rem',
                    background: 'var(--bg-surface)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: '4px',
                    fontSize: '0.825rem'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    <Server size={13} style={{ color: 'var(--accent-primary)' }} />
                    <strong style={{ color: 'var(--text-primary)' }}>{agent.name}</strong>
                  </div>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.75rem', color: 'var(--status-success)' }}>
                    Reliability: {(agent.reliability * 100).toFixed(0)}%
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
