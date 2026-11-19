import React from 'react';
import { Cpu, Activity, Layers, Server, Terminal, Shield, FileText } from 'lucide-react';

export default function Header({ activeTab, setActiveTab, backendConnected }) {
  const tabs = [
    { id: 'overview', label: 'Overview', icon: Cpu },
    { id: 'workflows', label: 'Workflows', icon: Layers },
    { id: 'agents', label: 'Agents', icon: Server },
    { id: 'capabilities', label: 'Capabilities', icon: Shield },
    { id: 'context', label: 'Context', icon: FileText },
    { id: 'observability', label: 'Observability', icon: Terminal },
  ];

  return (
    <header className="header">
      <div className="header-brand">
        <div className="header-logo">EAOS</div>
        <div>
          <h1 className="header-title">Enterprise Agent Orchestration System</h1>
          <div className="header-subtitle">Control Plane Engine • Milestone Phase 1</div>
        </div>
      </div>

      <nav className="nav-tabs">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              className={`nav-tab ${activeTab === tab.id ? 'active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              <Icon size={14} />
              {tab.label}
            </button>
          );
        })}
      </nav>

      <div className="system-status">
        <div className={`status-dot ${backendConnected ? '' : 'offline'}`} />
        <span>{backendConnected ? 'Operational' : 'Disconnected'}</span>
      </div>
    </header>
  );
}
