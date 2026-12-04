import { useState } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { ms, pct } from '../lib/format';
import { Button, Card, ErrorBox, Loading, PageHeader, StateBadge, Table, inputCls, td } from '../components/ui';
import { ExplainPage } from '../components/ExplainPage';

const TEMPLATE = JSON.stringify({
  agent_id: 'ext-forecaster', name: 'Forecaster', version: '0.1.0',
  description: 'Forecasts a metric (declaration only: no implementation is loaded in this process).',
  capabilities: ['forecasting'], max_concurrency: 2, timeout_s: 60,
}, null, 2);

export default function Agents() {
  const qc = useQueryClient();
  const agents = useQuery({ queryKey: ['agents'], queryFn: api.agents, refetchInterval: 15_000 });
  const metrics = useQueries({
    queries: (agents.data ?? []).map((a) => ({ queryKey: ['metrics', a.agent_key], queryFn: () => api.agentMetrics(a.agent_key) })),
  });
  const [showRegister, setShowRegister] = useState(false);
  const [contract, setContract] = useState(TEMPLATE);
  const refresh = () => qc.invalidateQueries({ queryKey: ['agents'] });

  const toggle = useMutation({ mutationFn: (v: { key: string; enabled: boolean }) => api.setEnabled(v.key, v.enabled), onSuccess: refresh });
  const register = useMutation({
    mutationFn: () => api.registerAgent(JSON.parse(contract)),
    onSuccess: () => { setShowRegister(false); refresh(); },
  });
  const parseError = (() => { try { JSON.parse(contract); return null; } catch (e) { return (e as Error).message; } })();

  return (
    <>
      <PageHeader title="Agents"
        subtitle="Registered agent contracts. Reliability and latency are computed from each agent's recorded attempts (neutral 50% prior with no history)."
        actions={<Button variant="primary" onClick={() => setShowRegister((v) => !v)}>Register contract</Button>} />
      <ExplainPage topic="agents" what="this agent list" facts={agents.data && agents.data.map((a, i) => ({
        agent: a.agent_key, status: a.enabled ? a.status : 'DISABLED', capabilities: a.capabilities,
        reliability_share: metrics[i]?.data?.reliability, recent_attempts_counted: metrics[i]?.data?.samples,
        median_time_of_a_successful_attempt: metrics[i]?.data?.p50_ms == null ? null : `${metrics[i]?.data?.p50_ms} ms`,
        simulated_fault: a.fault ?? null,
      }))} />

      {showRegister && (
        <Card title="Register an agent contract" className="mb-5">
          <p className="mb-3 text-sm text-fg-2">
            An agent registered here has no code loaded in this process, so it is stored as <b>not executable / OFFLINE</b> and
            the runtime will not route work to it (remote HTTP/MCP agents come in Part II).
          </p>
          <textarea className={inputCls + ' h-56 font-mono text-xs'} value={contract} onChange={(e) => setContract(e.target.value)} spellCheck={false} />
          {parseError && <p className="mt-2 text-xs text-err">JSON: {parseError}</p>}
          <ErrorBox error={register.error} />
          <div className="mt-3 flex gap-2">
            <Button variant="primary" disabled={!!parseError || register.isPending} onClick={() => register.mutate()}>Register</Button>
            <Button onClick={() => setShowRegister(false)}>Cancel</Button>
          </div>
        </Card>
      )}

      <Card>
        <ErrorBox error={agents.error ?? toggle.error} />
        {agents.isLoading ? <Loading /> : (
          <Table head={['Agent', 'Status', 'Runtime', 'Capabilities', 'Reliability', 'Latency p50', 'Samples', 'Enabled']}>
            {(agents.data ?? []).map((a, i) => {
              const m = metrics[i]?.data;
              return (
                <tr key={a.agent_key} className="hover:bg-elevated">
                  <td className={td}>
                    <Link to={`/agents/${a.agent_key}`} className="font-mono text-accent">{a.agent_key}</Link>
                    <div className="text-xs text-muted">{a.name} · v{a.version}{!a.executable && ' · not executable'}</div>
                    {a.fault && (
                      <div className="mt-1 inline-block rounded border border-warn/50 px-1.5 py-0.5 text-[11px] text-warn">
                        simulated fault: {Math.round(a.fault.failure_rate * 100)}% failures{a.fault.latency_ms ? ` · +${a.fault.latency_ms} ms` : ''}
                      </div>
                    )}
                  </td>
                  <td className={td}><StateBadge state={a.enabled ? a.status : 'DISABLED'} /></td>
                  <td className={td + ' text-fg-2'}>{a.runtime_type}</td>
                  <td className={td}>
                    <div className="flex max-w-sm flex-wrap gap-1">
                      {a.capabilities.map((c) => <span key={c} className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[11px] text-fg-2">{c}</span>)}
                    </div>
                  </td>
                  <td className={td + ' font-mono'} title={m ? `${m.successes} ok / ${m.failures} failed / ${m.timeouts} timed out; Beta(${m.prior.alpha},${m.prior.beta}) prior` : ''}>
                    {m ? pct(m.reliability) : '…'}
                  </td>
                  <td className={td + ' font-mono text-fg-2'}>{m ? ms(m.p50_ms) : '…'}</td>
                  <td className={td + ' font-mono text-fg-2'}>{m?.samples ?? '…'}</td>
                  <td className={td}>
                    <button className="text-xs text-accent hover:underline disabled:opacity-40" disabled={toggle.isPending}
                      onClick={() => toggle.mutate({ key: a.agent_key, enabled: !a.enabled })}>
                      {a.enabled ? 'Disable' : 'Enable'}
                    </button>
                  </td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
    </>
  );
}
