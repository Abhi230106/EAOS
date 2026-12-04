import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { useEventStream } from '../lib/stream';
import { duration, ms, pct, seconds, shortId, time } from '../lib/format';
import { Card, Empty, ErrorBox, Loading, PageHeader, StateBadge, Stat, Table, td } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';
import { EventLog } from '../components/EventLog';

type O = {
  runs: { total: number; by_state: Record<string, number>; last_24h: number; duration_s_p50: number | null; duration_s_p95: number | null };
  attempts: { total: number; success_rate: number | null; duration_ms_p50: number | null; duration_ms_p95: number | null };
  agents: { total: number; by_status: Record<string, number>; enabled: number; executable: number; runnable: number };
  llm: { calls: number; failed: number; tokens_in: number | null; tokens_out: number | null };
  events: { last_seq: number | null };
  definitions: Record<string, string>;
};

export default function Overview() {
  const qc = useQueryClient();
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview, refetchInterval: 15_000 });
  const runs = useQuery({ queryKey: ['runs', 8], queryFn: () => api.runs(8), refetchInterval: 15_000 });
  const llm = useQuery({ queryKey: ['llm-health'], queryFn: api.llmHealth, refetchInterval: 30_000 });
  const o = overview.data as O | undefined;
  // live feed of every run; the starting point is fixed once (a little before "now") so refreshes don't reconnect
  const [startAfter, setStartAfter] = useState<number | null>(null);
  useEffect(() => {
    if (o && startAfter === null) setStartAfter(Math.max((o.events.last_seq ?? 0) - 25, 0));
  }, [o, startAfter]);
  const feed = useEventStream(null, startAfter, {
    keep: 200,
    onEvent: (e) => {
      if (e.event_type.startsWith('RUN_')) {
        qc.invalidateQueries({ queryKey: ['runs'] });
        qc.invalidateQueries({ queryKey: ['overview'] });
      }
    },
  });

  return (
    <>
      <PageHeader title="Overview" subtitle="Every figure on this page is aggregated from the EAOS database or measured live." />
      <ErrorBox error={overview.error} />
      <ExplainPage topic="overview" what="this overview" facts={o && {
        workflow_runs: { total_runs: o.runs.total, runs_started_in_last_24_hours: o.runs.last_24h,
          runs_by_final_state: o.runs.by_state, median_run_duration: `${o.runs.duration_s_p50} s`,
          run_duration_95th_percentile: `${o.runs.duration_s_p95} s` },
        task_attempts: { total_attempts: o.attempts.total, share_of_attempts_that_succeeded: o.attempts.success_rate,
          median_time_of_a_successful_attempt: `${o.attempts.duration_ms_p50} ms`,
          successful_attempt_time_95th_percentile: `${o.attempts.duration_ms_p95} ms` },
        agent_instances: { total: o.agents.total, online: o.agents.by_status.ONLINE ?? 0, able_to_take_work_now: o.agents.runnable },
        ai_model: { calls: o.llm.calls, failed_calls: o.llm.failed, tokens_sent: o.llm.tokens_in, tokens_received: o.llm.tokens_out },
        how_figures_are_calculated: o.definitions,
        model_providers: llm.data?.providers,
        recent_runs: runs.data?.map((r) => ({ objective: r.objective, state: r.state })),
      }} />
      {!o ? <Loading /> : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Runs" value={o.runs.total} hint={`${o.runs.last_24h} in the last 24 h`} />
          <Stat label="Attempt success rate" value={pct(o.attempts.success_rate)}
            hint={o.definitions.success_rate}
            tone={o.attempts.success_rate === null ? undefined : o.attempts.success_rate >= 0.9 ? 'ok' : 'warn'} />
          <Stat label="Attempt latency p50 / p95" value={<span className="text-xl">{ms(o.attempts.duration_ms_p50)} / {ms(o.attempts.duration_ms_p95)}</span>}
            hint="successful task attempts" />
          <Stat label="Run time p50 / p95" value={<span className="text-xl">{seconds(o.runs.duration_s_p50)} / {seconds(o.runs.duration_s_p95)}</span>}
            hint="started → finished" />
          <Stat label="Agents online" value={`${o.agents.by_status.ONLINE ?? 0}/${o.agents.total}`}
            hint={`${o.agents.runnable} runnable now`} />
          <Stat label="Task attempts" value={o.attempts.total} />
          <Stat label="Model calls" value={o.llm.calls} hint={`${o.llm.failed} failed`} tone={o.llm.failed ? 'warn' : undefined} />
          <Stat label="Model tokens in / out" value={<span className="text-xl">{o.llm.tokens_in ?? 0} / {o.llm.tokens_out ?? 0}</span>} />
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-3" title="Recent runs" actions={<Link to="/workflows/new" className="text-sm text-accent">New run →</Link>}>
          <ErrorBox error={runs.error} />
          {runs.data && runs.data.length === 0 && <Empty>No runs yet. Start one from the Workflow Builder.</Empty>}
          {runs.data && runs.data.length > 0 && (
            <Table head={['Run', 'Objective', 'State', 'Started', 'Duration']}>
              {runs.data.map((r) => (
                <tr key={r.id} className="hover:bg-elevated">
                  <td className={td}><Link className="font-mono text-accent" to={`/runs/${r.id}`}>{shortId(r.id)}</Link></td>
                  <td className={td + ' max-w-[16rem] truncate text-fg-2'} title={r.objective}>{r.objective}</td>
                  <td className={td}><StateBadge state={r.state} /></td>
                  <td className={td + ' whitespace-nowrap text-fg-2'}>{time(r.started_at)}</td>
                  <td className={td + ' whitespace-nowrap font-mono text-fg-2'}>{duration(r.started_at, r.finished_at)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card className="lg:col-span-2" title="Model providers">
          <ErrorBox error={llm.error} />
          {llm.data && Object.entries(llm.data.providers).map(([name, p]) => (
            <div key={name} className="mb-2 flex items-center justify-between rounded-md border border-line px-3 py-2 text-sm">
              <div>
                <span className="font-mono">{name}</span>
                {name === llm.data!.default_provider && <span className="ml-2 text-xs text-muted">default</span>}
                <div className="text-xs text-muted">
                  {p.configured ? String(p.default_model ?? '') : String(p.reason ?? 'not configured')}
                </div>
              </div>
              <StateBadge state={p.ok ? 'ONLINE' : p.configured ? 'OFFLINE' : 'DISABLED'} />
            </div>
          ))}
        </Card>
      </div>

      <Card className="mt-5" title="Live events (all runs)"
        actions={<span className="text-xs text-muted">stream: {feed.status}</span>}>
        <EventLog events={feed.events} showRun height="h-72" />
      </Card>
    </>
  );
}
