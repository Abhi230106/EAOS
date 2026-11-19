import React from 'react';
import { Target, CheckCircle, Award, Calculator, Info } from 'lucide-react';

export default function AgentSelectionView({ agentSelections }) {
  if (!agentSelections || agentSelections.length === 0) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <Target size={18} />
            Agent Selection Policy & Weighted Scoring Engine
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem', fontSize: '0.9rem' }}>
          Candidate agent scoring breakdown will populate upon workflow execution.
        </div>
      </div>
    );
  }

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Target size={18} />
          Agent Selection Policy & Weighted Scoring Engine
        </div>
        <span className="badge badge-info">DETERMINISTIC WEIGHTED POLICY</span>
      </div>

      <div style={{
        background: 'var(--bg-primary)',
        border: '1px solid var(--border-subtle)',
        borderRadius: '6px',
        padding: '0.85rem 1rem',
        fontSize: '0.825rem',
        color: 'var(--text-secondary)',
        marginBottom: '1.25rem',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '0.5rem'
      }}>
        <div>
          Policy Formula: <strong style={{ color: 'var(--accent-primary)', fontFamily: 'var(--font-mono)' }}>Final Score = 0.40 × CapMatch + 0.25 × Reliability + 0.15 × Availability + 0.20 × Performance</strong>
        </div>
        <div style={{ fontFamily: 'var(--font-mono)', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
          Weights: 40% Cap / 25% Rel / 15% Avail / 20% Perf
        </div>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
        {agentSelections.map((sel) => (
          <div key={sel.task_id} style={{ background: 'var(--bg-primary)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.85rem', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div>
                <span className="badge badge-info" style={{ marginRight: '0.5rem' }}>{sel.task_id}</span>
                <strong style={{ fontSize: '0.95rem', color: 'var(--text-primary)' }}>{sel.task_name}</strong>
              </div>
              <div style={{ fontSize: '0.825rem', color: 'var(--status-success)', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
                <CheckCircle size={14} /> Selected: {sel.selected_agent.agent_name} (Score: {sel.selected_agent.final_score.toFixed(3)})
              </div>
            </div>

            <div className="table-wrapper">
              <table className="table">
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Candidate Agent</th>
                    <th>Cap Match (40%)</th>
                    <th>Reliability (25%)</th>
                    <th>Availability (15%)</th>
                    <th>Performance (20%)</th>
                    <th>Final Score</th>
                    <th>Selection Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {sel.candidate_scores.map((cand, idx) => {
                    const isSelected = cand.agent_id === sel.selected_agent.agent_id;
                    return (
                      <tr
                        key={cand.agent_id}
                        style={{
                          backgroundColor: isSelected ? 'rgba(111, 207, 151, 0.05)' : 'transparent'
                        }}
                      >
                        <td>
                          {idx === 0 ? (
                            <span className="badge badge-success">#1 SELECTED</span>
                          ) : (
                            <span className="badge badge-muted">#{idx + 1}</span>
                          )}
                        </td>
                        <td style={{ fontWeight: isSelected ? 700 : 500, color: isSelected ? 'var(--status-success)' : 'var(--text-primary)' }}>
                          {cand.agent_name}
                        </td>
                        <td style={{ fontFamily: 'var(--font-mono)' }}>{(cand.capability_match_score * 100).toFixed(0)}%</td>
                        <td style={{ fontFamily: 'var(--font-mono)' }}>{(cand.reliability * 100).toFixed(0)}%</td>
                        <td style={{ fontFamily: 'var(--font-mono)' }}>{(cand.availability * 100).toFixed(0)}%</td>
                        <td style={{ fontFamily: 'var(--font-mono)' }}>{((cand.performance || 0.9) * 100).toFixed(0)}%</td>
                        <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: isSelected ? 'var(--status-success)' : 'var(--accent-primary)' }}>
                          {cand.final_score.toFixed(3)}
                        </td>
                        <td style={{ fontSize: '0.775rem', color: 'var(--text-secondary)' }}>
                          {cand.selection_reason || 'Highest weighted policy score.'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
