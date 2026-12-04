import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../lib/api';
import { dateTime, ms, pct, shortId } from '../lib/format';
import type { Agent } from '../lib/types';
import { Button, Card, Empty, ErrorBox, Field, Json, Loading, PageHeader, StateBadge, Stat, Table, inputCls, td } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';

export default function AgentDetail() {
  const { key = '' } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const agent = useQuery({ queryKey: ['agent', key], queryFn: () => api.agent(key) });
  const health = useQuery({ queryKey: ['agent-health', key], queryFn: () => api.agentHealth(key) });
  const metrics = useQuery({ queryKey: ['metrics', key], queryFn: () => api.agentMetrics(key) });
  const attempts = useQuery({ queryKey: ['agent-attempts', key], queryFn: () => api.agentAttempts(key) });
  const check = useMutation({
    mutationFn: () => api.checkAgent(key),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['agent-health', key] }); qc.invalidateQueries({ queryKey: ['agent', key] }); },
  });
  const remove = useMutation({ mutationFn: () => api.deleteAgent(key), onSuccess: () => { qc.invalidateQueries({ queryKey: ['agents'] }); nav('/agents'); } });

  if (agent.isLoading) return <Loading />;
  if (agent.error || !agent.data) return <ErrorBox error={agent.error} />;
  const a = agent.data;
  const m = metrics.data;

  return (
    <>
      <PageHeader
        title={<span className="font-mono">{a.agent_key}</span>}
        subtitle={`${a.name} · v${a.version} · ${a.runtime_type}${a.executable ? '' : ' · no implementation loaded (not executable)'}`}
        actions={<>
          <StateBadge state={a.enabled ? a.status : 'DISABLED'} />
          <Button onClick={() => check.mutate()} disabled={check.isPending}>Run health check</Button>
          {!a.executable && <Button variant="danger" onClick={() => remove.mutate()} disabled={remove.isPending}>Delete</Button>}
        </>} />
      <ErrorBox error={check.error ?? remove.error} />
      <p className="mb-5 max-w-3xl text-sm text-fg-2">{a.description}</p>

      <ExplainPage topic="agent" what="this agent" facts={{
        agent: a.agent_key, name: a.name, description: a.description, status: a.enabled ? a.status : 'DISABLED',
        capabilities: a.capabilities, permitted_tools: a.permitted_tools, time_limit_per_attempt: `${a.timeout_s} s`,
        max_tasks_at_the_same_time: a.max_concurrency, inputs: Object.keys((a.input_schema.properties as object | undefined) ?? {}),
        outputs: Object.keys((a.output_schema.properties as object | undefined) ?? {}),
        track_record: m && { reliability_share: m.reliability, recent_attempts_counted: m.samples, successes: m.successes,
          failures: m.failures, timeouts: m.timeouts,
          median_time_of_a_successful_attempt: m.p50_ms === null ? 'no successful attempts yet' : `${m.p50_ms} ms`,
          attempts_running_now: m.in_flight,
          formula: `(successes + ${m.prior.alpha}) / (attempts + ${m.prior.alpha + m.prior.beta}) over the last ${m.window} attempts` },
        simulated_fault: a.fault ?? null,
        recent_attempts: (attempts.data ?? []).map((t) => ({ state: t.state, error: t.error_code,
          simulated_fault: !!t.injected, duration: t.duration_ms === null ? null : `${t.duration_ms} ms` })),
      }} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Reliability" value={m ? pct(m.reliability) : '…'}
          hint={m ? `(successes + ${m.prior.alpha}) / (n + ${m.prior.alpha + m.prior.beta}) over last ${m.window} attempts` : ''} />
        <Stat label="Samples" value={m?.samples ?? '…'} hint={m ? `${m.successes} ok · ${m.failures} failed · ${m.timeouts} timed out` : ''} />
        <Stat label="Latency p50" value={m ? ms(m.p50_ms) : '…'} hint="median successful attempt" />
        <Stat label="In flight" value={m?.in_flight ?? '…'} hint={`max concurrency ${a.max_concurrency}`} />
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card title="Contract">
          <dl className="mb-3 grid grid-cols-2 gap-y-1 text-sm">
            <dt className="text-muted">Capabilities</dt><dd className="font-mono text-xs">{a.capabilities.join(', ')}</dd>
            <dt className="text-muted">Permitted tools</dt><dd className="font-mono text-xs">{a.permitted_tools.join(', ') || '—'}</dd>
            <dt className="text-muted">Timeout</dt><dd>{a.timeout_s} s</dd>
            <dt className="text-muted">Cost hint</dt><dd>{a.cost_hint}</dd>
            <dt className="text-muted">Last heartbeat</dt><dd>{dateTime(a.last_heartbeat_at)}</dd>
          </dl>
          <div className="mb-1 text-xs uppercase tracking-wider text-muted">Input schema</div>
          <Json value={a.input_schema} maxHeight="max-h-40" />
          <div className="mb-1 mt-3 text-xs uppercase tracking-wider text-muted">Output schema</div>
          <Json value={a.output_schema} maxHeight="max-h-60" />
        </Card>

        <div className="space-y-5">
          <FaultCard agent={a} />
          <Card title="Health checks">
            <ErrorBox error={health.error} />
            {health.data?.recent_checks.length === 0 && <Empty>No checks recorded.</Empty>}
            <Table head={['When', 'Status', 'Latency', 'Detail']}>
              {(health.data?.recent_checks ?? []).map((c, i) => (
                <tr key={i}>
                  <td className={td + ' text-fg-2'}>{dateTime(c.checked_at)}</td>
                  <td className={td}><StateBadge state={c.status} /></td>
                  <td className={td + ' font-mono text-fg-2'}>{ms(c.latency_ms)}</td>
                  <td className={td + ' max-w-xs truncate font-mono text-[11px] text-muted'} title={JSON.stringify(c.detail)}>{JSON.stringify(c.detail)}</td>
                </tr>
              ))}
            </Table>
          </Card>
          <Card title="Recent attempts">
            {attempts.data?.length === 0 && <Empty>This agent has not run any task yet.</Empty>}
            <Table head={['Run', 'Task', 'Attempt', 'State', 'Duration']}>
              {(attempts.data ?? []).map((t, i) => (
                <tr key={i}>
                  <td className={td}><Link className="font-mono text-accent" to={`/runs/${t.run_id}`}>{shortId(t.run_id)}</Link></td>
                  <td className={td + ' font-mono text-xs'}>{t.task_key}</td>
                  <td className={td}>{t.attempt_no}</td>
                  <td className={td}><StateBadge state={t.state} />{t.error_code && <span className="ml-2 font-mono text-[11px] text-err">{t.error_code}</span>}
                    {t.injected && <span className="ml-2 rounded border border-warn/50 px-1 text-[11px] text-warn">simulated</span>}</td>
                  <td className={td + ' font-mono text-fg-2'}>{ms(t.duration_ms)}</td>
                </tr>
              ))}
            </Table>
          </Card>
        </div>
      </div>
    </>
  );
}

/** Operator tool (D-32): degrade this instance on purpose to watch routing learn and fail over. */
export function FaultCard({ agent }: { agent: Agent }) {
  const qc = useQueryClient();
  const [rate, setRate] = useState(agent.fault ? String(Math.round(agent.fault.failure_rate * 100)) : '50');
  const [latency, setLatency] = useState(agent.fault ? String(agent.fault.latency_ms) : '0');
  const refresh = () => { qc.invalidateQueries({ queryKey: ['agent', agent.agent_key] }); qc.invalidateQueries({ queryKey: ['agents'] }); };
  const apply = useMutation({ mutationFn: () => api.setFault(agent.agent_key, Number(rate) / 100, Number(latency)), onSuccess: refresh });
  const clear = useMutation({ mutationFn: () => api.clearFault(agent.agent_key), onSuccess: refresh });
  const f = agent.fault;
  return (
    <Card title="Fault injection (simulated)" actions={f
      ? <span className="text-[11px] text-warn">active: {Math.round(f.failure_rate * 100)}% failures · +{f.latency_ms} ms{f.set_by ? ` · by ${f.set_by}` : ''}</span>
      : <span className="text-[11px] text-muted">off</span>}>
      <p className="mb-3 text-xs text-fg-2">
        Makes this instance fail a share of its attempts and/or answer more slowly, to test how routing reacts. Injected
        failures are real failed attempts of this instance (they lower its reliability) and are labelled <i>simulated</i> everywhere.
        Held in memory: cleared when the API restarts.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Failure rate %"><input className={inputCls + ' w-24'} type="number" min={0} max={100} value={rate} onChange={(e) => setRate(e.target.value)} /></Field>
        <Field label="Added latency ms"><input className={inputCls + ' w-28'} type="number" min={0} max={60000} value={latency} onChange={(e) => setLatency(e.target.value)} /></Field>
        <Button variant="primary" onClick={() => apply.mutate()} disabled={apply.isPending}>Apply</Button>
        <Button onClick={() => clear.mutate()} disabled={!f || clear.isPending}>Clear</Button>
      </div>
      <ErrorBox error={apply.error ?? clear.error} />
    </Card>
  );
}
