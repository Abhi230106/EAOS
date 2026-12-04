import { useState } from 'react';
import { X } from 'lucide-react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import type { PlanOut, Weights } from '../lib/types';
import { ms } from '../lib/format';
import { Dag } from '../components/Dag';
import { Button, Card, ErrorBox, Field, PageHeader, inputCls } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';

const DEFAULT_OBJECTIVE = 'Analyze the incident: detect anomalies, research likely causes, assess risk and write a report';
const MAX_UPLOAD = 5 * 1024 * 1024;

export default function WorkflowBuilder() {
  const nav = useNavigate();
  const samples = useQuery({ queryKey: ['samples'], queryFn: api.samples });
  const bundles = useQuery({ queryKey: ['bundles'], queryFn: api.bundles });
  const [artifacts, setArtifacts] = useState<Record<string, string>>({});
  const [scenario, setScenario] = useState<{ title: string; ground_truth: string[] } | null>(null);
  const [objective, setObjective] = useState(DEFAULT_OBJECTIVE);
  const [planner, setPlanner] = useState<'auto' | 'llm' | 'rule'>('rule');
  const [csv, setCsv] = useState<string | null>(null);
  const [datasetLabel, setDatasetLabel] = useState('none');
  const [maxParallel, setMaxParallel] = useState(4);
  const [override, setOverride] = useState(false);
  const [weights, setWeights] = useState<Weights>({ capability: 0.4, reliability: 0.25, availability: 0.15, performance: 0.2 });
  const [plan, setPlan] = useState<PlanOut | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const weightSum = Object.values(weights).reduce((a, b) => a + b, 0);
  const weightsOk = !override || Math.abs(weightSum - 1) < 1e-6;

  const pickSample = async (name: string) => {
    setPlan(null);
    if (!name) { setCsv(null); setDatasetLabel('none'); return; }
    const s = await api.sample(name);
    setCsv(s.csv); setDatasetLabel(`${name} (synthetic sample)`);
  };
  const pickBundle = async (name: string) => {
    setPlan(null);
    if (!name) { setScenario(null); setArtifacts({}); return; }
    const b = await api.bundle(name);
    setObjective(b.objective); setArtifacts(b.artifacts); setScenario({ title: b.title, ground_truth: b.ground_truth });
    setCsv(null); setDatasetLabel('none');
  };
  const addFiles = (files: FileList | null) => {
    setUploadError(null); setPlan(null);
    if (!files) return;
    const list = Array.from(files);
    const tooBig = list.find((f) => f.size > MAX_UPLOAD);
    if (tooBig) { setUploadError(`${tooBig.name} is larger than the 5 MB limit.`); return; }
    if (Object.keys(artifacts).length + list.length > 10) { setUploadError('At most 10 files per run.'); return; }
    Promise.all(list.map(async (f) => [f.name.replace(/[^A-Za-z0-9._-]/g, '_'), await f.text()] as const))
      .then((pairs) => setArtifacts((prev) => ({ ...prev, ...Object.fromEntries(pairs) })));
  };
  const removeFile = (name: string) => {
    setPlan(null);
    setArtifacts((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => k !== name)));
  };
  const upload = (file: File | undefined) => {
    setUploadError(null); setPlan(null);
    if (!file) return;
    if (file.size > MAX_UPLOAD) { setUploadError('File is larger than the 5 MB limit.'); return; }
    file.text().then((t) => { setCsv(t); setDatasetLabel(`${file.name} (${(file.size / 1024).toFixed(1)} KB)`); });
  };

  const preview = useMutation({
    mutationFn: () => api.plan({ objective, dataset_csv: csv, planner, artifacts }),
    onSuccess: setPlan,
  });
  const run = useMutation({
    mutationFn: () => api.createRun({
      plan: plan!.plan, dataset_csv: csv, artifacts, max_parallel: maxParallel, weights: override ? weights : null,
    }),
    onSuccess: (r) => nav(`/runs/${r.id}`),
  });

  return (
    <>
      <PageHeader title="Workflow Builder"
        subtitle="Describe the objective, attach data, preview the validated plan, then run it. Planning never executes anything." />
      <div className="grid gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-2" title="1 · Objective and data">
          <div className="space-y-4">
            <Field label="Scenario (synthetic sample bundle)" hint="Loads an objective and its input files. Planted problems are listed below.">
              <select className={inputCls} defaultValue="" onChange={(e) => pickBundle(e.target.value)}>
                <option value="">— none —</option>
                {(bundles.data ?? []).map((b) => <option key={b.name} value={b.name}>{b.title}</option>)}
              </select>
              {bundles.error && <p className="mt-1 text-xs text-err">Could not load scenarios: {(bundles.error as Error).message}</p>}
            </Field>
            {scenario && (
              <details className="rounded-md border border-line bg-bg px-3 py-2 text-xs text-fg-2">
                <summary className="cursor-pointer text-muted">Planted ground truth ({scenario.ground_truth.length})</summary>
                <ul className="mt-1 list-inside list-disc">{scenario.ground_truth.map((g) => <li key={g}>{g}</li>)}</ul>
              </details>
            )}
            <Field label="Objective">
              <textarea className={inputCls + ' h-24'} value={objective} onChange={(e) => { setObjective(e.target.value); setPlan(null); }} />
            </Field>
            <Field label="Input files" hint="Logs, CSV exports, JUnit XML, OpenAPI JSON, requirements.txt, Python source, documents… (≤ 10 files, 5 MB each)">
              {Object.keys(artifacts).length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {Object.entries(artifacts).map(([name, text]) => (
                    <span key={name} className="inline-flex items-center gap-1 rounded border border-line bg-elevated px-2 py-0.5 font-mono text-[11px] text-fg-2">
                      {name} <span className="text-muted">{(new Blob([text]).size / 1024).toFixed(1)} KB</span>
                      <button aria-label={`remove ${name}`} onClick={() => removeFile(name)} className="text-muted hover:text-err"><X className="h-3 w-3" /></button>
                    </span>
                  ))}
                </div>
              )}
              <input type="file" multiple className="block w-full text-xs text-fg-2 file:mr-3 file:rounded file:border-0 file:bg-elevated file:px-3 file:py-1.5 file:text-fg-2"
                onChange={(e) => addFiles(e.target.files)} />
            </Field>
            <Field label="Dataset CSV (incident analysis)" hint={<>Current: <span className="text-fg-2">{datasetLabel}</span></>}>
              <select className={inputCls} defaultValue="" onChange={(e) => pickSample(e.target.value)}>
                <option value="">— none / upload below —</option>
                {(samples.data ?? []).map((s) => (
                  <option key={s.name} value={s.name}>{s.name} · {s.rows} rows · synthetic</option>
                ))}
              </select>
              <input type="file" accept=".csv,text/csv" className="mt-2 block w-full text-xs text-fg-2 file:mr-3 file:rounded file:border-0 file:bg-elevated file:px-3 file:py-1.5 file:text-fg-2"
                onChange={(e) => upload(e.target.files?.[0])} />
              {uploadError && <p className="mt-1 text-xs text-err">{uploadError}</p>}
            </Field>
            <Field label="Planner" hint={planner === 'auto' ? 'LLM plan, validated; one repair; falls back to rules (reason recorded).'
              : planner === 'llm' ? 'LLM only: fails instead of falling back.' : 'Deterministic keyword rules (no model call).'}>
              <select className={inputCls} value={planner} onChange={(e) => { setPlanner(e.target.value as typeof planner); setPlan(null); }}>
                <option value="rule">rule (deterministic)</option>
                <option value="auto">auto (LLM → validate → fallback)</option>
                <option value="llm">llm only</option>
              </select>
            </Field>
            <Field label="Max parallel tasks">
              <input type="number" min={1} max={32} className={inputCls} value={maxParallel} onChange={(e) => setMaxParallel(Number(e.target.value))} />
            </Field>
            <div>
              <label className="flex items-center gap-2 text-sm text-fg-2">
                <input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} />
                Override routing weights for this run
              </label>
              {override && (
                <div className="mt-2 grid grid-cols-2 gap-2">
                  {(Object.keys(weights) as (keyof Weights)[]).map((k) => (
                    <Field key={k} label={k}>
                      <input type="number" step={0.05} min={0} max={1} className={inputCls} value={weights[k]}
                        onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })} />
                    </Field>
                  ))}
                  <p className={'col-span-2 text-xs ' + (weightsOk ? 'text-muted' : 'text-err')}>Sum = {weightSum.toFixed(2)} (must be 1.00)</p>
                </div>
              )}
            </div>
            <Button variant="primary" disabled={!objective.trim() || preview.isPending} onClick={() => preview.mutate()}>
              {preview.isPending ? (planner === 'rule' ? 'Planning…' : 'Planning with the model (can take ~30–70 s)…') : 'Preview plan'}
            </Button>
            <ErrorBox error={preview.error} />
          </div>
        </Card>

        <Card className="lg:col-span-3" title="2 · Validated plan" actions={plan && (
          <Button variant="primary" disabled={!weightsOk || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? 'Starting…' : 'Run this plan'}
          </Button>
        )}>
          <ErrorBox error={run.error} />
          {!plan && <p className="text-sm text-muted">Preview a plan to see the task graph the runtime will execute.</p>}
          {plan && (
            <div className="space-y-4">
              <ExplainPage topic="plan" what="this plan" facts={{
                objective, planner_used: plan.planner_used, fallback_reason: plan.fallback_reason,
                rationale: plan.plan.rationale, warnings: plan.warnings,
                corrections: plan.attempts.flatMap((a) => a.corrections ?? []),
                files: Object.keys(artifacts),
                steps: plan.plan.tasks.map((t) => ({ key: t.key, title: t.title, needs: t.required_capabilities,
                  waits_for: t.depends_on, optional: !!t.optional })),
              }} />
              <div className="flex flex-wrap gap-2 text-xs">
                <span className="rounded border border-line px-2 py-1">planner used: <b className="text-fg">{plan.planner_used}</b></span>
                {plan.plan.model && <span className="rounded border border-model/50 px-2 py-1 text-model">model: {plan.plan.model}</span>}
                <span className="rounded border border-line px-2 py-1">{plan.plan.tasks.length} tasks</span>
              </div>
              {plan.fallback_reason && (
                <div className="rounded-md border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn">
                  LLM plan rejected; using the rule plan. Reason: {plan.fallback_reason}
                </div>
              )}
              {plan.warnings.length > 0 && (
                <div className="rounded-md border border-warn/40 bg-warn/5 px-3 py-2 text-sm text-warn">
                  <div className="mb-1 font-medium">Tasks that will fail as planned:</div>
                  <ul className="list-inside list-disc text-xs">{plan.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                </div>
              )}
              <Dag tasks={plan.plan.tasks.map((t) => ({ ...t, depends_on: t.depends_on ?? [] }))} height={360} />
              {plan.plan.rationale && (
                <p className="text-sm text-fg-2">
                  <span className={'mr-2 rounded border px-1.5 py-0.5 text-[11px] ' + (plan.planner_used === 'llm' ? 'border-model/50 text-model' : 'border-line text-muted')}>
                    {plan.planner_used === 'llm' ? 'model-generated rationale' : 'rule rationale'}
                  </span>
                  {plan.plan.rationale}
                </p>
              )}
              {plan.attempts.length > 0 && (
                <details className="text-xs text-fg-2">
                  <summary className="cursor-pointer text-muted">LLM planning rounds ({plan.attempts.length})</summary>
                  {plan.attempts.map((a) => (
                    <div key={a.round} className="mt-2 rounded border border-line p-2">
                      Round {a.round} · {a.model} · {a.tokens_in ?? '?'}→{a.tokens_out ?? '?'} tokens · {ms(a.latency_ms)}
                      {a.issues.length ? <ul className="mt-1 list-inside list-disc text-warn">{a.issues.map((i) => <li key={i}>{i}</li>)}</ul>
                        : <div className="text-ok">no issues</div>}
                    </div>
                  ))}
                </details>
              )}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
