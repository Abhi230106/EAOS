import React, { useState, useRef } from 'react';
import { Play, Database, Terminal, Upload, FileText, CheckCircle2 } from 'lucide-react';

const DEMO_PRESETS = [
  {
    id: 'primary_demo',
    label: 'Primary Demonstration Workflow (6-Stage DAG)',
    prompt: "Analyze the provided dataset, identify anomalies, independently verify the findings and generate an executive report."
  },
  {
    id: 'security_audit',
    label: 'Security & Access Incident Audit',
    prompt: "Analyze operational log datasets, detect statistical outliers across system endpoints, cross-validate findings, evaluate risk matrix, and generate an executive report."
  },
  {
    id: 'financial_risk',
    label: 'Financial Transaction Risk Evaluation',
    prompt: "Profile financial transaction values, run numerical anomaly detection, independently analyze component variance, cross-verify, assess severity, and produce an executive summary."
  }
];

export default function TaskSubmission({ onSubmit, isRunning }) {
  const [prompt, setPrompt] = useState(DEMO_PRESETS[0].prompt);
  const [activePreset, setActivePreset] = useState('primary_demo');
  const [showCustomDataset, setShowCustomDataset] = useState(false);
  const [customCsv, setCustomCsv] = useState('');
  const [uploadedFileName, setUploadedFileName] = useState('');
  const [fileSize, setFileSize] = useState('');
  const fileInputRef = useRef(null);

  const handleSelectPreset = (preset) => {
    setActivePreset(preset.id);
    setPrompt(preset.prompt);
  };

  const handleFileUpload = (e) => {
    const file = e.target.files[0];
    if (!file) return;

    setUploadedFileName(file.name);
    setFileSize((file.size / 1024).toFixed(1) + ' KB');
    setShowCustomDataset(true);

    const reader = new FileReader();
    if (file.name.toLowerCase().endsWith('.pdf')) {
      reader.onload = (event) => {
        setCustomCsv(event.target.result);
      };
      reader.readAsDataURL(file);
    } else {
      reader.onload = (event) => {
        setCustomCsv(event.target.result || '');
      };
      reader.readAsText(file);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!prompt.trim() || isRunning) return;
    onSubmit(prompt, showCustomDataset ? customCsv : null);
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <Terminal size={18} />
          Workflow Submission & Natural Language Objective
        </div>
      </div>

      <div className="preset-group">
        {DEMO_PRESETS.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className={`preset-chip ${activePreset === preset.id ? 'active' : ''}`}
            onClick={() => handleSelectPreset(preset)}
            disabled={isRunning}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit}>
        <div className="form-group">
          <label className="form-label">Natural Language Objective</label>
          <textarea
            className="form-textarea"
            rows={3}
            value={prompt}
            onChange={(e) => {
              setPrompt(e.target.value);
              setActivePreset('');
            }}
            placeholder="Enter workflow objective prompt..."
            disabled={isRunning}
          />
        </div>

        {showCustomDataset && (
          <div className="form-group">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.4rem' }}>
              <label className="form-label" style={{ margin: 0 }}>Custom Dataset Input (CSV, Text, JSON, Excel, PDF)</label>
              {uploadedFileName && (
                <span className="badge badge-success" style={{ fontSize: '0.75rem' }}>
                  <CheckCircle2 size={12} style={{ verticalAlign: 'middle', marginRight: '4px' }} />
                  {uploadedFileName} ({fileSize})
                </span>
              )}
            </div>
            <textarea
              className="form-textarea"
              style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem' }}
              rows={4}
              value={customCsv}
              onChange={(e) => setCustomCsv(e.target.value)}
              placeholder="timestamp,system_component,response_time_ms,error_rate_pct,transaction_value_usd..."
              disabled={isRunning}
            />
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setShowCustomDataset(!showCustomDataset)}
              disabled={isRunning}
            >
              <Database size={14} />
              {showCustomDataset ? 'Use Built-In Sample Dataset' : 'Custom CSV/Dataset Text'}
            </button>

            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              style={{ display: 'none' }}
              accept=".csv,.txt,.json,.tsv,.xlsx,.xls,.pdf"
              disabled={isRunning}
            />

            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => fileInputRef.current && fileInputRef.current.click()}
              disabled={isRunning}
            >
              <Upload size={14} />
              Upload Dataset File (.csv, .xlsx, .pdf, .json)
            </button>
          </div>

          <button type="submit" className="btn btn-primary" disabled={isRunning || !prompt.trim()}>
            <Play size={14} />
            {isRunning ? 'Orchestrating Workflow...' : 'Execute Workflow'}
          </button>
        </div>
      </form>
    </div>
  );
}
