import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api } from '../lib/api';
import type { Candidate } from '../lib/types';
import { ms, pct, shortId } from '../lib/format';
import { Button, Card, Empty, ErrorBox, Field, Loading, PageHeader, StateBadge, inputCls } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';

const FEATURES = ['capability', 'reliability', 'availability', 'performance'] as const;
const FEATURE_HELP: Record<string, string> = {
  capability: 'required / declared capabilities (specialisation)',
  reliability: 'success rate from recorded attempts: posterior mean (greedy) or a posterior sample (thompson)',
  availability: 'free concurrency slots now (halved if DEGRADED)',
  performance: 'median latency vs. the other candidates (0.5 = typical or no history)',
};

function CandidateRow({ c, chosen }: { c: Candidate; chosen: boolean }) {
  const ev = c.evidence as Record<string, unknown>;
  return (
    <div className={'rounded-md border px-3 py-2 ' + (chosen ? 'border-accent/60 bg-accent/5' : 'border-line')}>
      <div className="flex items-center justify-between">
        <div className="font-mono text-sm">
          <span className="mr-2 text-muted">#{c.rank}</span>
          <Link to={`/agents/${c.agent_key}`} className="text-accent">{c.agent_key}</Link>
          {chosen && <span className="ml-2 text-[11px] text-accent">chosen</span>}
        </div>
        <div className="font-mono text-sm">score {c.score.toFixed(3)}</div>
      </div>
      <div className="mt-2 space-y-1">
        {FEATURES.map((f) => (
          <div key={f} className="grid grid-cols-[110px_1fr_120px] items-center gap-2 text-xs" title={FEATURE_HELP[f]}>
            <span className="text-fg-2">{f}</span>
            <div className="h-2 rounded bg-bg"><div className="h-2 rounded bg-accent-dim" style={{ width: `${Math.min(c.features[f], 1) * 100}%` }} /></div>
            <span className="font-mono text-muted">{c.features[f].toFixed(3)} → +{(c.contributions[f] ?? 0).toFixed(3)}</span>
          </div>
        ))}
      </div>
      <div className="mt-2 text-[11px] text-muted">
        evidence: {String(ev.samples)} attempt(s) ({String(ev.successes)} ok, {String(ev.failures)} failed, {String(ev.timeouts)} timed out) ·
        p50 {ms(ev.p50_ms as number | null)} · in flight {String(ev.in_flight)}/{String(ev.max_concurrency)} · {String(ev.status)}
        {ev.reliability_used === 'posterior sample' && <> · reliability sampled (mean {Number(ev.reliability_mean).toFixed(3)})</>}
      </div>
    </div>
  );
}

function Decision({ title, weights, ranked, rejected, chosen }: {
  title: React.ReactNode; weights: Record<string, unknown>; ranked: Candidate[]; rejected: { agent_key: string; reason: string }[]; chosen: string | null;
}) {
  return (
    <Card title={title} actions={<span className="font-mono text-[11px] text-muted">
      {String(weights.strategy ?? '')} · w = {FEATURES.map((f) => `${f.slice(0, 3)} ${Number(weights[f]).toFixed(2)}`).join(' · ')}
    </span>}>
      {ranked.length === 0 && <div className="mb-2 text-sm text-err">No eligible agent; the task fails with NO_ELIGIBLE_AGENT (never routed elsewhere).</div>}
      <div className="space-y-2">{ranked.map((c) => <CandidateRow key={c.agent_key} c={c} chosen={c.agent_key === chosen} />)}</div>
      {rejected.length > 0 && (
        <div className="mt-3">
          <div className="mb-1 text-xs uppercase tracking-wider text-muted">Rejected (declare the capabilities but are ineligible)</div>
          {rejected.map((r) => (
            <div key={r.agent_key} className="text-xs"><span className="font-mono text-fg-2">{r.agent_key}</span> — <span className="text-warn">{r.reason}</span></div>
          ))}
        </div>
      )}
    </Card>
  );
}

/** The figures a routing decision shows, without the bulky raw evidence. */
function routingFacts(d: ({ task: string; attempt: number; weights: Record<string, unknown>; ranked: Candidate[]; rejected: { agent_key: string; reason: string }[] })) {
  return {
    task: d.task, attempt: d.attempt, strategy: d.weights.strategy,
    weights: { capability: d.weights.capability, reliability: d.weights.reliability, availability: d.weights.availability,
      performance: d.weights.performance },
    chosen: d.ranked[0]?.agent_key ?? null,
    candidates: d.ranked.map((c) => {
      const ev = c.evidence as Record<string, unknown>;
      return { agent: c.agent_key, rank: c.rank, score: c.score, features: c.features,
        history: { recent_attempts: ev.samples, successes: ev.successes, failures: ev.failures,
          median_time_of_a_successful_attempt: ev.p50_ms == null ? null : `${ev.p50_ms} ms` } };
    }),
    rejected: d.rejected,
  };
}

function RunRouting({ id }: { id: string }) {
  const run = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id) });
  const sel = useQuery({ queryKey: ['selections', id], queryFn: () => api.selections(id) });
  if (run.isLoading || sel.isLoading) return <Loading />;
  const tasks = new Map((run.data?.tasks ?? []).map((t) => [t.id, t]));
  return (
    <>
      <PageHeader title={<>Routing for run <Link className="font-mono text-accent" to={`/runs/${id}`}>{shortId(id)}</Link></>}
        subtitle="Every routing decision as persisted: eligibility filter, then score = Σ weight × feature. Ties: lower cost, then key." />
      <ErrorBox error={run.error ?? sel.error} />
      <ExplainPage topic="routing" what="these routing decisions" facts={sel.data && sel.data.map((d) => routingFacts({
        task: tasks.get(d.run_task_id)?.task_key ?? d.run_task_id, attempt: d.attempt_no, weights: d.weights,
        ranked: d.ranked, rejected: d.rejected }))} />
      {sel.data?.length === 0 && <Empty>No routing decisions recorded for this run yet.</Empty>}
      <div className="space-y-5">
        {(sel.data ?? []).map((d) => {
          const t = tasks.get(d.run_task_id);
          const chosen = d.ranked.length ? d.ranked[0].agent_key : null;
          return (
            <Decision key={d.run_task_id + d.attempt_no} weights={d.weights} ranked={d.ranked} rejected={d.rejected} chosen={chosen}
              title={<span><span className="font-mono text-accent">{t?.task_key ?? d.run_task_id}</span>
                <span className="ml-2 text-xs text-muted">needs {(d.weights.required_capabilities as string[] | undefined)?.join(', ')}</span>
                {t && <span className="ml-2"><StateBadge state={t.state} /></span>}</span>} />
          );
        })}
      </div>
    </>
  );
}

function PreviewRouting() {
  const runs = useQuery({ queryKey: ['runs', 10], queryFn: () => api.runs(10) });
  const caps = useQuery({ queryKey: ['capabilities'], queryFn: api.capabilities });
  const [input, setInput] = useState('anomaly_detection');
  const preview = useMutation({ mutationFn: () => api.preview(input.split(',').map((s) => s.trim()).filter(Boolean)) });
  return (
    <>
      <PageHeader title="Routing Inspector" subtitle="Preview how a task would be routed right now (nothing runs or is saved), or open a run's recorded decisions." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Preview routing" className="lg:col-span-2">
          <div className="flex items-end gap-2">
            <div className="flex-1"><Field label="Required capabilities (comma-separated)">
              <input className={inputCls} value={input} onChange={(e) => setInput(e.target.value)} list="caps" />
              <datalist id="caps">{(caps.data ?? []).map((c) => <option key={c.capability} value={c.capability} />)}</datalist>
            </Field></div>
            <Button variant="primary" onClick={() => preview.mutate()} disabled={preview.isPending}>Preview</Button>
          </div>
          <ErrorBox error={preview.error} />
          {preview.data && (
            <div className="mt-4">
              <ExplainPage topic="routing" what="this routing preview" facts={routingFacts({ task: input, attempt: 1,
                weights: preview.data.weights, ranked: preview.data.ranked, rejected: preview.data.rejected })} />
              <Decision title={<span>Would choose: <span className="font-mono text-accent">{preview.data.chosen ?? 'nobody'}</span></span>}
                weights={preview.data.weights} ranked={preview.data.ranked} rejected={preview.data.rejected} chosen={preview.data.chosen} />
            </div>
          )}
        </Card>
        <Card title="Recorded decisions by run">
          {(runs.data ?? []).length === 0 && <Empty>No runs yet.</Empty>}
          {(runs.data ?? []).map((r) => (
            <Link key={r.id} to={`/runs/${r.id}/routing`} className="flex items-center justify-between border-b border-line py-2 text-sm hover:text-accent">
              <span className="font-mono">{shortId(r.id)}</span><StateBadge state={r.state} />
            </Link>
          ))}
          <p className="mt-3 text-[11px] text-muted">Reliability shown as {pct(0.5)} means "no history yet" (neutral prior).</p>
        </Card>
      </div>
    </>
  );
}

export default function RoutingInspector() {
  const { id } = useParams();
  return id ? <RunRouting id={id} /> : <PreviewRouting />;
}
