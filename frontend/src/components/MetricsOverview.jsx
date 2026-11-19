import React from 'react';
import { Users, CheckCircle2, Clock, Zap, AlertCircle, PlayCircle } from 'lucide-react';

export default function MetricsOverview({ metrics }) {
  const items = [
    { label: 'Registered Agents', value: metrics.registeredAgents, icon: Users, color: '#06b6d4' },
    { label: 'Available Agents', value: metrics.availableAgents, icon: Zap, color: '#10b981' },
    { label: 'Active Workflows', value: metrics.activeWorkflows, icon: PlayCircle, color: '#6366f1' },
    { label: 'Completed Tasks', value: metrics.completedTasks, icon: CheckCircle2, color: '#10b981' },
    { label: 'Failed Tasks', value: metrics.failedTasks, icon: AlertCircle, color: '#f43f5e' },
    { label: 'Execution Time', value: `${metrics.executionTimeSec}s`, icon: Clock, color: '#f59e0b' },
  ];

  return (
    <div className="metrics-grid">
      {items.map((item, idx) => {
        const Icon = item.icon;
        return (
          <div key={idx} className="metric-card">
            <div className="metric-info">
              <span className="metric-label">{item.label}</span>
              <span className="metric-value">{item.value}</span>
            </div>
            <div className="metric-icon" style={{ borderColor: item.color, color: item.color }}>
              <Icon size={20} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
