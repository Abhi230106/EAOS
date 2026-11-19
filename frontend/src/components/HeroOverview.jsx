import React from 'react';
import { Play, Server, ArrowRight, ShieldCheck, Cpu } from 'lucide-react';

export default function HeroOverview({ onRunWorkflowClick, onExploreAgentsClick }) {
  return (
    <div className="hero-section">
      <div>
        <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-primary)', fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', marginBottom: '0.4rem' }}>
          Production Agent Control Platform
        </div>
        <h2 className="hero-heading">Orchestrate intelligence. Not just agents.</h2>
        <p className="hero-subtext">
          Transform natural-language objectives into coordinated, dependency-aware execution workflows. Dynamically discover capabilities, calculate weighted selection policies, execute ready DAG nodes concurrently, and inspect shared execution context.
        </p>
      </div>

      <div className="hero-actions">
        <button className="btn btn-primary" onClick={onRunWorkflowClick}>
          <Play size={15} />
          Run Workflow
        </button>

        <button className="btn btn-secondary" onClick={onExploreAgentsClick}>
          <Server size={15} />
          Explore Agents
        </button>
      </div>
    </div>
  );
}
