import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Download } from 'lucide-react';
import { api } from '../lib/api';
import type { Json as JsonT, RunTask } from '../lib/types';
import { shortId } from '../lib/format';
import { Button, Card, Empty, ErrorBox, Json, KindBadge, Loading, PageHeader, StateBadge } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';

const LABELS: Record<string, string> = {
  profile: 'Dataset profile', quality: 'Data quality', anomalies: 'Outlier detection', statistics: 'Statistics',
  verification: 'Independent verification', risk: 'Risk assessment',
};

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

function Report({ task, runId }: { task: RunTask; runId: string }) {
  const o = task.output as JsonT & {
    title?: string; facts?: Record<string, JsonT>; missing_sections?: Record<string, string>; narrative?: string | null;
    narrative_status?: string; narrative_model?: string | null; unverified_numbers?: string[];
    research?: { context?: string; possible_causes?: string[]; checks?: string[]; model?: string }; markdown?: string;
  };
  const research = o.research && Object.keys(o.research).length ? o.research : null;
  return (
    <Card title={<span className="flex items-center gap-2">Report <KindBadge kind={task.findings_kind} /></span>}
      actions={o.markdown && <Button onClick={() => download(`eaos-report-${shortId(runId)}.md`, o.markdown!)}><Download className="h-4 w-4" />report.md</Button>}>
      <h3 className="mb-4 text-base font-medium">{o.title}</h3>

      <div className="mb-2 flex items-center gap-2 text-xs uppercase tracking-wider text-accent">Computed findings</div>
      <div className="grid gap-3 md:grid-cols-2">
        {Object.entries(o.facts ?? {}).map(([role, facts]) => (
          <div key={role} className="rounded-md border border-accent/25 bg-bg p-3">
            <div className="mb-2 text-sm font-medium">{LABELS[role] ?? role}</div>
            <Json value={facts} maxHeight="max-h-56" />
          </div>
        ))}
      </div>
      {o.missing_sections && Object.keys(o.missing_sections).length > 0 && (
        <p className="mt-3 text-xs text-muted">Not included: {Object.entries(o.missing_sections).map(([k, v]) => `${k} (${v})`).join('; ')}</p>
      )}

      <div className="mb-2 mt-6 text-xs uppercase tracking-wider text-model">Model-generated interpretation — not verified against the data</div>
      <div className="rounded-md border border-model/40 bg-model/5 p-3 text-sm leading-relaxed">
        {o.narrative ? (
          <>
            <div className="mb-2 text-[11px] text-model">narrative by {o.narrative_model}</div>
            <p className="whitespace-pre-wrap text-fg-2">{o.narrative}</p>
            {o.unverified_numbers && o.unverified_numbers.length > 0 ? (
              <p className="mt-3 rounded border border-warn/40 bg-warn/10 px-2 py-1 text-xs text-warn">
                Numbers not found in the computed findings: {o.unverified_numbers.join(', ')}
              </p>
            ) : (
              <p className="mt-3 text-[11px] text-muted">
                Every number in the narrative appears in the computed findings. This does not prove each is attached to the right claim; compare with the facts above.
              </p>
            )}
          </>
        ) : <span className="text-muted">Narrative {o.narrative_status}.</span>}
      </div>
      {research && (
        <div className="mt-3 rounded-md border border-model/40 bg-model/5 p-3 text-sm">
          <div className="mb-1 text-[11px] text-model">research notes by {research.model} (model-generated)</div>
          <p className="text-fg-2">{research.context}</p>
          <div className="mt-2 grid gap-3 md:grid-cols-2">
            <div><div className="text-xs text-muted">Possible causes</div><ul className="list-inside list-disc text-fg-2">{research.possible_causes?.map((c) => <li key={c}>{c}</li>)}</ul></div>
            <div><div className="text-xs text-muted">Checks</div><ul className="list-inside list-disc text-fg-2">{research.checks?.map((c) => <li key={c}>{c}</li>)}</ul></div>
          </div>
        </div>
      )}
    </Card>
  );
}

function RunContext({ id }: { id: string }) {
  const run = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id) });
  const ctx = useQuery({ queryKey: ['context', id, run.data?.state], queryFn: () => api.context(id) });
  const [key, setKey] = useState<string | null>(null);
  if (run.isLoading) return <Loading />;
  const tasks = new Map((run.data?.tasks ?? []).map((t) => [t.task_key, t]));
  const report = run.data?.tasks.find((t) => t.required_capabilities.includes('report_generation') && t.output);
  const keys = Object.keys(ctx.data ?? {});
  const shown = key ?? keys[0] ?? null;
  return (
    <>
      <PageHeader title={<>Context & artifacts · <Link className="font-mono text-accent" to={`/runs/${id}`}>{shortId(id)}</Link></>}
        subtitle="Run-scoped shared context: one versioned entry per task that succeeded. Nothing here is shared with other runs." />
      <ErrorBox error={run.error ?? ctx.error} />
      <ExplainPage topic="context" what="this run's results" facts={run.data && {
        objective: run.data.objective, state: run.data.state,
        steps: run.data.tasks.map((t) => ({ step: t.title, state: t.state, provenance: t.findings_kind,
          summary: (t.output as { summary?: string } | null)?.summary ?? null, error: t.error?.message ?? null })),
        stored_entries: Object.keys(ctx.data ?? {}),
      }} />
      {report && <div className="mb-5"><Report task={report} runId={id} /></div>}
      <Card title="Task results" className="mb-5">
        <div className="divide-y divide-line">
          {(run.data?.tasks ?? []).map((t) => {
            const out = t.output as { summary?: string; markdown?: string } | null;
            return (
              <div key={t.task_key} className="flex flex-wrap items-start gap-3 py-2 text-sm">
                <span className="w-40 shrink-0 font-mono text-xs text-accent">{t.task_key}</span>
                <StateBadge state={t.state} />
                <KindBadge kind={t.findings_kind} />
                <span className="min-w-0 flex-1 text-fg-2">{out?.summary ?? (t.error ? String(t.error.message ?? '') : '—')}</span>
                {out?.markdown && t !== report && (
                  <Button onClick={() => download(`eaos-${t.task_key}-${shortId(id)}.md`, out.markdown!)}>
                    <Download className="h-4 w-4" />{t.task_key}.md
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      </Card>
      <Card title="Shared context">
        {keys.length === 0 ? <Empty>No context entries (no task has succeeded yet).</Empty> : (
          <div className="grid gap-4 md:grid-cols-[220px_1fr]">
            <div className="space-y-1">
              {keys.map((k) => (
                <button key={k} onClick={() => setKey(k)}
                  className={'flex w-full items-center justify-between rounded px-2 py-1.5 text-left font-mono text-xs ' + (k === shown ? 'bg-accent/10 text-accent' : 'text-fg-2 hover:bg-elevated')}>
                  {k === '_explanation' ? 'plain-language explanation' : k}
                  <KindBadge kind={k === '_explanation' ? 'model_generated' : tasks.get(k)?.findings_kind} />
                </button>
              ))}
            </div>
            {shown && <Json value={ctx.data![shown]} maxHeight="max-h-[36rem]" />}
          </div>
        )}
      </Card>
    </>
  );
}

function Picker() {
  const runs = useQuery({ queryKey: ['runs', 30], queryFn: () => api.runs(30) });
  return (
    <>
      <PageHeader title="Context & Artifacts" subtitle="Choose a run to see its shared context and report." />
      <Card>
        {runs.data?.length === 0 && <Empty>No runs yet.</Empty>}
        {(runs.data ?? []).map((r) => (
          <Link key={r.id} to={`/runs/${r.id}/context`} className="flex items-center justify-between gap-4 border-b border-line py-2 text-sm hover:text-accent">
            <span className="font-mono">{shortId(r.id)}</span>
            <span className="min-w-0 flex-1 truncate text-fg-2">{r.objective}</span>
            <StateBadge state={r.state} />
          </Link>
        ))}
      </Card>
    </>
  );
}

export default function ContextArtifacts() {
  const { id } = useParams();
  return id ? <RunContext id={id} /> : <Picker />;
}
