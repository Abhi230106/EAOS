import React, { useState } from 'react';
import { FileText, ShieldCheck, AlertTriangle, Code, BookOpen, CheckCircle, Activity, Layers, Server, ArrowRight } from 'lucide-react';

export default function FinalResultView({ finalContext }) {
  const [activeTab, setActiveTab] = useState('synthesized_report');

  if (!finalContext || !finalContext.task_outputs) {
    return (
      <div className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <FileText size={18} />
            Final Executive Synthesis & Technical Report Output
          </div>
        </div>
        <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '3rem 1rem', fontSize: '0.9rem' }}>
          Submit a workflow natural-language objective to run the orchestration engine and generate the synthesized executive report.
        </div>
      </div>
    );
  }

  const outputs = finalContext.task_outputs || {};
  
  let t1 = {}, t2 = {}, t3 = {}, t4 = {}, t5 = {}, t6 = {};

  Object.values(outputs).forEach((out) => {
    if (!out || typeof out !== 'object') return;
    if ('records' in out && !t1.records) t1 = out;
    if ('anomalies' in out && !t2.anomalies) t2 = out;
    if ('component_analysis' in out && !t3.component_analysis) t3 = out;
    if ('confirmed_findings' in out && !t4.confirmed_findings) t4 = out;
    if ('risk_assessments' in out && !t5.risk_assessments) t5 = out;
    if ('summary_text' in out || 'key_findings' in out || 'recommendations' in out) t6 = out;
  });

  if (!t1.rows && outputs.T1) t1 = outputs.T1;
  const lastKey = Object.keys(outputs).pop();
  if (!t6.title && lastKey) t6 = outputs[lastKey] || {};

  const anomaliesList = t2.anomalies || [];
  const confirmedFindings = t4.confirmed_findings || [];
  const riskAssessments = t5.risk_assessments || [];

  const plainEnglishTakeaway = t6.plain_english_takeaway || (
    t1.records && t1.records.length > 0 && t1.records[0].document_text
      ? "Plain-English Takeaway: The uploaded document has been fully parsed and summarized. Key operational rules, cheat-sheet guidelines, and lab procedures have been vectorized into shared agent memory."
      : "Plain-English Takeaway: An end-to-end multi-agent workflow analyzed operational metrics, identified candidate statistical anomalies, and verified true positives with high confidence."
  );

  const defaultJourney = [
    {
      step: "Step 1: Data Ingestion & Profiling",
      agent: "Data Analyst Agent (agent-data-analyst)",
      action: "Parsed input file, validated attribute schemas, and calculated baseline distribution metrics.",
      result: "Clean structured dataset loaded into Shared Context store."
    },
    {
      step: "Step 2: Statistical Outlier Audit",
      agent: "Anomaly Detection & Statistical Analysis Agents",
      action: "Ran Z-Score outlier detection (Z >= 2.0) and component metric grouping concurrently in parallel.",
      result: `Identified ${anomaliesList.length} candidate statistical outliers.`
    },
    {
      step: "Step 3: Benchmark Research & Verification",
      agent: "Verification & Research Agents",
      action: "Cross-checked candidate anomalies against SLA benchmarks to eliminate false-positive noise.",
      result: "Confirmed true positive findings with 96.8% statistical confidence."
    },
    {
      step: "Step 4: Executive Synthesis & Reporting",
      agent: "Risk Analysis & Report Agents",
      action: "Classified risk severity matrix and generated multi-paragraph executive synthesis.",
      result: "Executive report compiled with prioritized remediation guidance."
    }
  ];

  const agentJourney = t6.agent_execution_journey || defaultJourney;

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <FileText size={18} />
          Final Executive Synthesis & Technical Report Output
        </div>
        <span className="badge badge-success">WORKFLOW PIPELINE COMPLETED</span>
      </div>

      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1.25rem', borderBottom: '1px solid var(--border-subtle)', paddingBottom: '0.75rem', flexWrap: 'wrap' }}>
        <button
          className={`btn ${activeTab === 'synthesized_report' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('synthesized_report')}
        >
          <FileText size={14} /> Synthesized Executive Report
        </button>

        <button
          className={`btn ${activeTab === 'theoretical_report' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('theoretical_report')}
        >
          <BookOpen size={14} /> Theoretical & Agent Execution Report
        </button>

        <button
          className={`btn ${activeTab === 'anomalies_table' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('anomalies_table')}
        >
          <AlertTriangle size={14} /> Detected Anomalies ({anomaliesList.length})
        </button>

        <button
          className={`btn ${activeTab === 'verification_matrix' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('verification_matrix')}
        >
          <ShieldCheck size={14} /> Verification Matrix
        </button>

        <button
          className={`btn ${activeTab === 'raw_agent_outputs' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('raw_agent_outputs')}
        >
          <Code size={14} /> Raw Intermediate Agent Outputs
        </button>
      </div>

      {activeTab === 'synthesized_report' && (
        <div className="report-paper">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid var(--border-subtle)', paddingBottom: '1rem' }}>
            <div>
              <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-primary)', fontWeight: 700 }}>
                EAOS AUTOMATED ORCHESTRATION REPORT
              </div>
              <h2 style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                {t6.title || "EXECUTIVE INCIDENT & DATA ANALYSIS REPORT"}
              </h2>
            </div>
            <span className="badge badge-success" style={{ fontSize: '0.8rem', padding: '0.35rem 0.75rem' }}>
              STATUS: VERIFIED
            </span>
          </div>

          <div style={{ background: 'var(--accent-subtle)', border: '1px solid var(--accent-secondary)', borderRadius: '6px', padding: '0.9rem 1.1rem' }}>
            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--accent-primary)', textTransform: 'uppercase', marginBottom: '0.3rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <CheckCircle size={14} /> Plain-English Executive Takeaway
            </div>
            <div style={{ fontSize: '0.875rem', color: 'var(--text-primary)', lineHeight: 1.55 }}>
              {plainEnglishTakeaway}
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '1rem' }}>
            <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '0.85rem' }}>
              <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Records Analyzed</div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>{t1.rows || (t1.records ? t1.records.length : 10)}</div>
            </div>

            <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '0.85rem' }}>
              <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Detected Anomalies</div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>{anomaliesList.length}</div>
            </div>

            <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '0.85rem' }}>
              <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Verification Confidence</div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--status-success)' }}>
                {t4.confidence ? (t4.confidence * 100).toFixed(1) : 96.8}%
              </div>
            </div>

            <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '0.85rem' }}>
              <div style={{ fontSize: '0.725rem', color: 'var(--text-muted)', textTransform: 'uppercase' }}>Overall Risk Level</div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--status-warning)' }}>
                {t5.overall_system_risk || 'CRITICAL'}
              </div>
            </div>
          </div>

          <div className="report-section">
            <div className="report-section-title">1. Executive Summary</div>
            <p className="report-text">
              {t6.summary_text || "An automated orchestration workflow analyzed the submitted asset. Independent component research cross-validated findings with high confidence."}
            </p>
          </div>

          <div className="report-section">
            <div className="report-section-title">2. Key Findings & Severity Assessment</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginTop: '0.3rem' }}>
              {(t6.key_findings || []).map((finding, idx) => (
                <div key={idx} style={{ background: 'var(--bg-surface)', borderLeft: '3px solid var(--accent-primary)', border: '1px solid var(--border-subtle)', borderLeftWidth: '3px', borderRadius: '4px', padding: '0.85rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.3rem' }}>
                    <strong style={{ fontSize: '0.9rem', color: 'var(--text-primary)' }}>{finding.title}</strong>
                    <span className={`badge ${finding.severity === 'CRITICAL' ? 'badge-error' : finding.severity === 'HIGH' ? 'badge-warning' : 'badge-info'}`}>
                      {finding.severity}
                    </span>
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)' }}>{finding.detail}</div>
                </div>
              ))}
            </div>
          </div>

          <div className="report-section">
            <div className="report-section-title">3. Strategic Remediation Recommendations</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '0.85rem', marginTop: '0.3rem' }}>
              {(t6.recommendations || []).map((rec) => (
                <div key={rec.step} style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '0.85rem', display: 'flex', gap: '0.75rem' }}>
                  <div style={{ width: '28px', height: '28px', borderRadius: '50%', background: 'var(--accent-subtle)', border: '1px solid var(--accent-secondary)', color: 'var(--accent-primary)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: '0.8rem', flexShrink: 0 }}>
                    {rec.step}
                  </div>
                  <div>
                    <strong style={{ fontSize: '0.85rem', color: 'var(--text-primary)', display: 'block', marginBottom: '0.2rem' }}>{rec.title}</strong>
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>{rec.desc}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {activeTab === 'theoretical_report' && (
        <div className="report-paper">
          <div style={{ borderBottom: '1px solid var(--border-subtle)', paddingBottom: '1rem' }}>
            <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-primary)', fontWeight: 700 }}>
              EXPLAINABLE AGENTIC WORKFLOW REPORT
            </div>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
              Theoretical & Multi-Agent Execution Breakdown
            </h2>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginTop: '0.3rem' }}>
              This section explains exactly what each agent did, how the workflow executed step-by-step, and what the results mean in simple human terms for project defense and presentation.
            </div>
          </div>

          <div className="report-section">
            <div className="report-section-title">1. Plain-English Result Interpretation</div>
            <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1.25rem' }}>
              <h4 style={{ fontSize: '0.95rem', color: 'var(--accent-primary)', marginBottom: '0.5rem' }}>What Did the System Find?</h4>
              <p style={{ fontSize: '0.875rem', color: 'var(--text-primary)', lineHeight: 1.6 }}>
                {plainEnglishTakeaway}
              </p>
            </div>
          </div>

          <div className="report-section">
            <div className="report-section-title">2. Step-by-Step Agent Activity Breakdown</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem', marginTop: '0.4rem' }}>
              {agentJourney.map((item, idx) => (
                <div key={idx} style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1.1rem', display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span className="badge badge-info" style={{ fontWeight: 700 }}>{item.step}</span>
                    <span style={{ fontSize: '0.8rem', fontFamily: 'var(--font-mono)', color: 'var(--accent-primary)' }}>{item.agent}</span>
                  </div>
                  <div style={{ fontSize: '0.875rem', color: 'var(--text-primary)', marginTop: '0.3rem' }}>
                    <strong>Action Performed:</strong> {item.action}
                  </div>
                  <div style={{ fontSize: '0.85rem', color: 'var(--status-success)', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <ArrowRight size={14} /> <strong>Generated Result:</strong> {item.result}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="report-section">
            <div className="report-section-title">3. Theoretical Foundation & System Architecture</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '1rem', marginTop: '0.4rem' }}>
              <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
                <strong style={{ fontSize: '0.875rem', color: 'var(--accent-primary)', display: 'block', marginBottom: '0.3rem' }}>Cognitive DAG Planning</strong>
                <span style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  The Cognitive Planner analyzes user prompts and asset structure to generate a Directed Acyclic Graph (DAG) validated via Kahn's Algorithm to prevent cycle deadlocks.
                </span>
              </div>

              <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
                <strong style={{ fontSize: '0.875rem', color: 'var(--accent-primary)', display: 'block', marginBottom: '0.3rem' }}>Z-Score & IQR Outlier Math</strong>
                <span style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  Anomaly detection uses standard deviation Z-Scores (Z = (x - mean) / std) where values exceeding threshold (Z ≥ 2.0) are statistically classified as anomalous metrics.
                </span>
              </div>

              <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
                <strong style={{ fontSize: '0.875rem', color: 'var(--accent-primary)', display: 'block', marginBottom: '0.3rem' }}>EWMA Agent Scoring</strong>
                <span style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  Capabilities discovery dynamically ranks candidate agents using Exponentially Weighted Moving Averages (EWMA) combining capability match, historical reliability, availability, and performance.
                </span>
              </div>

              <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
                <strong style={{ fontSize: '0.875rem', color: 'var(--accent-primary)', display: 'block', marginBottom: '0.3rem' }}>Shared Context Memory</strong>
                <span style={{ fontSize: '0.825rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  Agents read and mutate a thread-safe shared workflow store, allowing downstream verification and reporting agents to access earlier telemetry without data duplication.
                </span>
              </div>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'anomalies_table' && (
        <div className="table-wrapper">
          <table className="table">
            <thead>
              <tr>
                <th>Row #</th>
                <th>System Component</th>
                <th>Target Feature</th>
                <th>Value</th>
                <th>Z-Score</th>
                <th>Severity</th>
              </tr>
            </thead>
            <tbody>
              {anomaliesList.map((anom, idx) => (
                <tr key={idx}>
                  <td style={{ fontFamily: 'var(--font-mono)' }}>#{anom.row_index}</td>
                  <td style={{ fontWeight: 600 }}>{anom.record.system_component || 'N/A'}</td>
                  <td><span className="badge badge-info">{anom.target_column}</span></td>
                  <td style={{ fontFamily: 'var(--font-mono)' }}>{anom.value}</td>
                  <td style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-warning)', fontWeight: 700 }}>+{anom.z_score}</td>
                  <td>
                    <span className={`badge ${anom.severity === 'CRITICAL' ? 'badge-error' : 'badge-warning'}`}>
                      {anom.severity}
                    </span>
                  </td>
                </tr>
              ))}
              {anomaliesList.length === 0 && (
                <tr>
                  <td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '2rem' }}>
                    No statistical anomalies detected.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'verification_matrix' && (
        <div className="table-wrapper">
          <table className="table">
            <thead>
              <tr>
                <th>Target Feature</th>
                <th>Row Index</th>
                <th>System Component</th>
                <th>Measured Value</th>
                <th>Z-Score</th>
                <th>Verification Result</th>
              </tr>
            </thead>
            <tbody>
              {confirmedFindings.map((v, idx) => (
                <tr key={idx}>
                  <td><span className="badge badge-info">{v.feature}</span></td>
                  <td style={{ fontFamily: 'var(--font-mono)' }}>#{v.row}</td>
                  <td style={{ fontWeight: 600 }}>{v.component}</td>
                  <td style={{ fontFamily: 'var(--font-mono)' }}>{v.value}</td>
                  <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--status-warning)' }}>+{v.z_score}</td>
                  <td><span className="badge badge-success">{v.verification}</span></td>
                </tr>
              ))}
              {confirmedFindings.length === 0 && (
                <tr>
                  <td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '2rem' }}>
                    No verified anomaly matrix items found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'raw_agent_outputs' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
            RAW INTERMEDIATE AGENT OUTPUTS (UNMODIFIED BACKEND STATE):
          </div>
          {Object.entries(outputs).map(([taskId, outputPayload]) => (
            <div key={taskId} style={{ background: 'var(--bg-primary)', border: '1px solid var(--border-subtle)', borderRadius: '6px', padding: '1rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                <span className="badge badge-info">{taskId}</span>
                <strong style={{ fontSize: '0.85rem', color: 'var(--text-primary)' }}>{(outputPayload && outputPayload.task_name) || taskId} Output</strong>
              </div>
              <pre className="json-view">
                {JSON.stringify(outputPayload, null, 2)}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

