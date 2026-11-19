import React, { useState } from 'react';
import { Server, UserPlus, Trash2, X, Activity } from 'lucide-react';

export default function AgentRegistryView({ agents, onRegisterAgent, onDeleteAgent }) {
  const [showModal, setShowModal] = useState(false);
  const [newAgent, setNewAgent] = useState({
    id: '',
    name: '',
    description: '',
    capabilities: '',
    reliability: 0.95,
    availability: 1.0,
    performance: 0.92,
  });

  const handleRegister = (e) => {
    e.preventDefault();
    if (!newAgent.id || !newAgent.name) return;

    const caps = newAgent.capabilities
      .split(',')
      .map((c) => c.trim())
      .filter((c) => c.length > 0);

    onRegisterAgent({
      ...newAgent,
      capabilities: caps,
      reliability: parseFloat(newAgent.reliability),
      availability: parseFloat(newAgent.availability),
      performance: parseFloat(newAgent.performance),
      status: 'ONLINE',
      execution_count: 0
    });

    setNewAgent({
      id: '',
      name: '',
      description: '',
      capabilities: '',
      reliability: 0.95,
      availability: 1.0,
      performance: 0.92
    });
    setShowModal(false);
  };

  const renderAgentStatus = (status) => {
    switch (status) {
      case 'ONLINE':
        return <span className="badge badge-success">ONLINE</span>;
      case 'BUSY':
        return <span className="badge badge-info">BUSY</span>;
      case 'OFFLINE':
        return <span className="badge badge-error">OFFLINE</span>;
      default:
        return <span className="badge badge-muted">IDLE</span>;
    }
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Server size={18} />
          Central Agent Registry ({agents.length} Specialized Agents)
        </div>
        <button className="btn btn-secondary" onClick={() => setShowModal(true)}>
          <UserPlus size={14} />
          Register Agent
        </button>
      </div>

      <div className="table-wrapper">
        <table className="table">
          <thead>
            <tr>
              <th>Agent ID</th>
              <th>Agent Name</th>
              <th>Status</th>
              <th>Capabilities</th>
              <th>Reliability</th>
              <th>Availability</th>
              <th>Performance</th>
              <th>Exec Count</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {agents.map((agent) => (
              <tr key={agent.id}>
                <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--accent-primary)' }}>
                  {agent.id}
                </td>
                <td style={{ fontWeight: 600 }}>{agent.name}</td>
                <td>{renderAgentStatus(agent.status)}</td>
                <td>
                  <div style={{ display: 'flex', gap: '0.3rem', flexWrap: 'wrap' }}>
                    {agent.capabilities.map((cap, i) => (
                      <span key={i} className="badge badge-info">{cap}</span>
                    ))}
                  </div>
                </td>
                <td style={{ fontFamily: 'var(--font-mono)' }}>{(agent.reliability * 100).toFixed(0)}%</td>
                <td style={{ fontFamily: 'var(--font-mono)' }}>{(agent.availability * 100).toFixed(0)}%</td>
                <td style={{ fontFamily: 'var(--font-mono)' }}>{((agent.performance || 0.9) * 100).toFixed(0)}%</td>
                <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{agent.execution_count || 0}</td>
                <td>
                  <button
                    className="btn btn-secondary"
                    style={{ padding: '0.25rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => onDeleteAgent(agent.id)}
                    title="Remove Agent"
                  >
                    <Trash2 size={12} />
                  </button>
                </td>
              </tr>
            ))}
            {agents.length === 0 && (
              <tr>
                <td colSpan={9} style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '2rem' }}>
                  No agents registered in central fabric.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {showModal && (
        <div className="drawer-overlay" onClick={() => setShowModal(false)}>
          <div className="drawer-content" style={{ maxWidth: '480px' }} onClick={(e) => e.stopPropagation()}>
            <div className="drawer-header">
              <h3 style={{ fontSize: '1.1rem', fontWeight: 700 }}>Register Agent</h3>
              <button style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }} onClick={() => setShowModal(false)}>
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleRegister} style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              <div className="form-group">
                <label className="form-label">Agent ID</label>
                <input
                  className="form-input"
                  placeholder="e.g. agent-security"
                  value={newAgent.id}
                  onChange={(e) => setNewAgent({ ...newAgent, id: e.target.value })}
                  required
                />
              </div>

              <div className="form-group">
                <label className="form-label">Agent Name</label>
                <input
                  className="form-input"
                  placeholder="e.g. Security Audit Agent"
                  value={newAgent.name}
                  onChange={(e) => setNewAgent({ ...newAgent, name: e.target.value })}
                  required
                />
              </div>

              <div className="form-group">
                <label className="form-label">Description</label>
                <input
                  className="form-input"
                  placeholder="Performs automated security audit validations."
                  value={newAgent.description}
                  onChange={(e) => setNewAgent({ ...newAgent, description: e.target.value })}
                />
              </div>

              <div className="form-group">
                <label className="form-label">Capabilities (Comma-separated)</label>
                <input
                  className="form-input"
                  placeholder="anomaly_detection, security_scan"
                  value={newAgent.capabilities}
                  onChange={(e) => setNewAgent({ ...newAgent, capabilities: e.target.value })}
                  required
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '0.5rem' }}>
                <div className="form-group">
                  <label className="form-label">Reliability</label>
                  <input
                    type="number" step="0.01" min="0" max="1" className="form-input"
                    value={newAgent.reliability}
                    onChange={(e) => setNewAgent({ ...newAgent, reliability: e.target.value })}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Availability</label>
                  <input
                    type="number" step="0.01" min="0" max="1" className="form-input"
                    value={newAgent.availability}
                    onChange={(e) => setNewAgent({ ...newAgent, availability: e.target.value })}
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">Performance</label>
                  <input
                    type="number" step="0.01" min="0" max="1" className="form-input"
                    value={newAgent.performance}
                    onChange={(e) => setNewAgent({ ...newAgent, performance: e.target.value })}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', marginTop: '0.5rem' }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowModal(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Register Agent
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
