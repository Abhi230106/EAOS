import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { useEventStream } from '../lib/stream';
import { ms, num, shortId, time } from '../lib/format';
import { Card, Empty, ErrorBox, PageHeader, StateBadge, Table, td } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';
import { EventLog } from '../components/EventLog';

function Bars({ data }: { data: Record<string, number> }) {
  const max = Math.max(1, ...Object.values(data));
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return <Empty>No data yet.</Empty>;
  return (
    <div className="space-y-1.5">
      {entries.map(([k, v]) => (
        <div key={k} className="grid grid-cols-[150px_1fr_60px] items-center gap-2 text-xs">
          <StateBadge state={k} />
          <div className="h-2 rounded bg-bg"><div className="h-2 rounded bg-accent-dim" style={{ width: `${(v / max) * 100}%` }} /></div>
          <span className="text-right font-mono text-fg-2">{v}</span>
        </div>
      ))}
    </div>
  );
}

export default function Observability() {
  const o = useQuery({ queryKey: ['overview'], queryFn: api.overview, refetchInterval: 10_000 });
  const usage = useQuery({ queryKey: ['llm-usage'], queryFn: api.llmUsage, refetchInterval: 15_000 });
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings });
  const ov = o.data as { runs: { by_state: Record<string, number> }; attempts: { by_state: Record<string, number> };
    events: { last_seq: number | null } } | undefined;
  // "from now": start after the newest event that existed when the page opened (fixed once)
  const [startAfter, setStartAfter] = useState<number | null>(null);
  useEffect(() => { if (ov && startAfter === null) setStartAfter(ov.events.last_seq ?? 0); }, [ov, startAfter]);
  const feed = useEventStream(null, startAfter, { keep: 500 });
  const exporter = (settings.data?.telemetry as { otel_exporter?: string } | undefined)?.otel_exporter;

  return (
    <>
      <PageHeader title="Observability"
        subtitle={<>Database aggregates, model usage as recorded per call, and the live event stream. OpenTelemetry exporter: <span className="font-mono text-fg">{exporter ?? '…'}</span> (traces go to the console or an OTLP collector, not this page; each run shows its trace id).</>} />
      <ErrorBox error={o.error ?? usage.error} />
      <ExplainPage topic="observability" what="this page" facts={ov && {
        runs_by_state: ov.runs.by_state, task_attempts_by_state: ov.attempts.by_state,
        model_usage_by_model: usage.data?.totals, telemetry_exporter: exporter,
      }} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Runs by state"><Bars data={ov?.runs.by_state ?? {}} /></Card>
        <Card title="Task attempts by state"><Bars data={ov?.attempts.by_state ?? {}} /></Card>
      </div>

      <Card className="mt-5" title="Model usage (llm_usage)">
        <Table head={['Provider', 'Model', 'Calls', 'Failed', 'Tokens in', 'Tokens out', 'Cost (USD)', 'Avg latency']}>
          {(usage.data?.totals ?? []).map((t, i) => (
            <tr key={i}>
              <td className={td + ' font-mono'}>{String(t.provider)}</td>
              <td className={td + ' font-mono text-xs'}>{String(t.model)}</td>
              <td className={td}>{num(t.calls)}</td>
              <td className={td + (Number(t.failed) ? ' text-warn' : '')}>{num(t.failed)}</td>
              <td className={td}>{num(t.tokens_in)}</td>
              <td className={td}>{num(t.tokens_out)}</td>
              <td className={td} title="NULL when no price is configured — never estimated">{t.cost_usd === null ? 'unknown' : num(t.cost_usd, 6)}</td>
              <td className={td + ' font-mono'}>{ms(t.avg_latency_ms as number | null)}</td>
            </tr>
          ))}
        </Table>
        {usage.data?.totals.length === 0 && <Empty>No model calls recorded.</Empty>}
        {!!usage.data?.recent.length && (
          <details className="mt-3 text-xs">
            <summary className="cursor-pointer text-muted">Recent calls ({usage.data.recent.length})</summary>
            <Table head={['When', 'Purpose', 'Model', 'Run', 'Tokens', 'Latency', 'Result']}>
              {usage.data.recent.map((r) => (
                <tr key={String(r.id)}>
                  <td className={td + ' text-fg-2'}>{time(r.created_at as string)}</td>
                  <td className={td}>{String(r.purpose)}</td>
                  <td className={td + ' font-mono'}>{String(r.model)}</td>
                  <td className={td}>{r.run_id ? <Link className="font-mono text-accent" to={`/runs/${r.run_id}`}>{shortId(String(r.run_id))}</Link> : '—'}</td>
                  <td className={td + ' font-mono'}>{num(r.tokens_in)} → {num(r.tokens_out)}</td>
                  <td className={td + ' font-mono'}>{ms(r.latency_ms as number | null)}</td>
                  <td className={td}>{r.succeeded ? <span className="text-ok">ok</span> : <span className="text-err" title={String(r.error)}>failed</span>}</td>
                </tr>
              ))}
            </Table>
          </details>
        )}
      </Card>

      <Card className="mt-5" title="Live event stream (all runs, from now)" actions={<span className="text-xs text-muted">{feed.status}</span>}>
        <EventLog events={feed.events} showRun height="h-80" />
      </Card>
    </>
  );
}
