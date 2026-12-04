import { useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Download, X } from 'lucide-react';
import { api } from '../lib/api';
import { useEventStream } from '../lib/stream';
import type { RunTask } from '../lib/types';
import { dateTime, duration, ms, shortId } from '../lib/format';
import { Dag } from '../components/Dag';
import { PlainLanguageCard, RawJson, ReadableFindings, TaskPlainLanguage } from '../components/Readable';
import { downloadText, reportMarkdown, type TaskExplanation } from '../lib/readable';
import { EventLog } from '../components/EventLog';
import { Button, Card, ErrorBox, Json, KindBadge, Loading, PageHeader, StateBadge, Table, td } from '../components/ui';

function TaskInspector({ runId, task, onClose, explanation }: {
  runId: string; task: RunTask; onClose: () => void; explanation?: TaskExplanation;
}) {
  const attempts = useQuery({
    queryKey: ['attempts', runId, task.task_key, task.attempt_count, task.state],
    queryFn: () => api.attempts(runId, task.task_key),
  });
  const out = task.output as Record<string, unknown> | null;
  return (
    <div className="fixed inset-y-0 right-0 z-20 w-[min(640px,100vw)] overflow-y-auto border-l border-line bg-surface shadow-2xl">
      <div className="sticky top-0 flex items-center justify-between border-b border-line bg-surface px-5 py-3">
        <div>
          <div className="font-mono text-accent">{task.task_key}</div>
          <div className="text-xs text-fg-2">{task.title}</div>
        </div>
        <button onClick={onClose} className="text-muted hover:text-fg"><X className="h-5 w-5" /></button>
      </div>
      <div className="space-y-4 p-5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <StateBadge state={task.state} /><KindBadge kind={task.findings_kind} />
          {task.optional && <span className="rounded border border-line px-1.5 py-0.5 text-[11px] text-muted">optional</span>}
          <span className="text-xs text-muted">agent: <span className="font-mono text-fg-2">{task.assigned_agent_key ?? '—'}</span></span>
        </div>
        {task.description && <p className="text-fg-2">{task.description}</p>}
        <div className="text-xs text-muted">needs {task.required_capabilities.join(', ')} · depends on {task.depends_on.join(', ') || 'nothing'}</div>
        {out && typeof out.summary === 'string' && (
          <div className="rounded-md border border-line bg-bg px-3 py-2">{out.summary}</div>
        )}
        {explanation && <TaskPlainLanguage te={explanation} />}
        {out && out.findings !== undefined && (<>
          <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted">Key findings <KindBadge kind={task.findings_kind} /></div>
          <ReadableFindings value={out.findings} />
        </>)}
        {task.error && (
          <div className="rounded-md border border-err/40 bg-err/10 px-3 py-2 text-err">
            <span className="mr-2 font-mono text-xs">{String(task.error.code ?? '')}</span>{String(task.error.message ?? '')}
          </div>
        )}
        {Object.keys(task.inputs).length > 0 && (<><div className="text-xs uppercase tracking-wider text-muted">Declared inputs</div><Json value={task.inputs} maxHeight="max-h-40" /></>)}
        <div className="text-xs uppercase tracking-wider text-muted">Attempts</div>
        <Table head={['#', 'Agent', 'State', 'Duration', 'Error']}>
          {(attempts.data ?? []).map((a) => (
            <tr key={a.attempt_no}>
              <td className={td}>{a.attempt_no}</td>
              <td className={td + ' font-mono text-xs'}>{a.agent_key}</td>
              <td className={td}><StateBadge state={a.state} /></td>
              <td className={td + ' font-mono'}>{ms(a.duration_ms)}</td>
              <td className={td + ' text-xs text-err'}>{a.error ? String((a.error as { message?: string }).message ?? '') : ''}</td>
            </tr>
          ))}
        </Table>
        {out && <RawJson value={out} />}
      </div>
    </div>
  );
}

export default function RunMonitor() {
  const { id = '' } = useParams();
  const qc = useQueryClient();
  const run = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id) });
  const [selected, setSelected] = useState<string | null>(null);
  const pending = useRef<ReturnType<typeof setTimeout>>();
  // Each state-changing event refreshes the run (debounced); the events themselves come from the stream.
  const stream = useEventStream(id, 0, {
    onEvent: (e) => {
      if (!/^(TASK_|RUN_|AGENT_SELECTED)/.test(e.event_type)) return;
      clearTimeout(pending.current);
      pending.current = setTimeout(() => qc.invalidateQueries({ queryKey: ['run', id] }), 150);
    },
  });
  const cancel = useMutation({ mutationFn: () => api.cancelRun(id), onSuccess: () => qc.invalidateQueries({ queryKey: ['run', id] }) });
  const explanation = useQuery({ queryKey: ['explanation', id], queryFn: () => api.explanation(id), retry: 1 });
  const explain = useMutation({ mutationFn: () => api.explain(id), onSuccess: (e) => qc.setQueryData(['explanation', id], e) });
  const traceId = useMemo(() => {
    const started = stream.events.find((e) => e.event_type === 'RUN_STARTED');
    return (started?.payload?.trace_id as string | undefined) ?? null;
  }, [stream.events]);

  if (run.isLoading) return <Loading />;
  if (run.error || !run.data) return <ErrorBox error={run.error} />;
  const r = run.data;
  const task = r.tasks.find((t) => t.task_key === selected) ?? null;
  const planning = r.options.planning as { planner_used?: string; fallback_reason?: string | null } | undefined;

  return (
    <>
      <PageHeader
        title={<span>Run <span className="font-mono text-accent">{shortId(r.id)}</span></span>}
        subtitle={r.objective}
        actions={<>
          <StateBadge state={r.state} />
          <Link to={`/runs/${id}/routing`}><Button>Routing</Button></Link>
          <Link to={`/runs/${id}/context`}><Button>Context & report</Button></Link>
          <Button disabled={r.active} onClick={() => downloadText(`eaos-run-${shortId(r.id)}.md`, reportMarkdown(r, explanation.data ?? null))}>
            <Download className="h-4 w-4" />Download report
          </Button>
          {r.active && <Button variant="danger" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel run</Button>}
        </>} />
      <ErrorBox error={cancel.error} />
      <div className="mb-4 flex flex-wrap gap-x-6 gap-y-1 text-xs text-fg-2">
        <span>planner: <b className="text-fg">{planning?.planner_used ?? r.planner}</b></span>
        <span>started: {dateTime(r.started_at)}</span>
        <span>duration: <span className="font-mono">{duration(r.started_at, r.finished_at)}</span></span>
        <span>max parallel: {String(r.options.max_parallel ?? '—')}</span>
        <span>stream: {stream.status}{stream.endState ? ` (${stream.endState})` : ''}</span>
        {traceId && <span>trace: <span className="font-mono">{traceId}</span></span>}
      </div>
      {planning?.fallback_reason && (
        <div className="mb-4 rounded-md border border-warn/40 bg-warn/10 px-3 py-2 text-xs text-warn">LLM plan rejected; rule plan used: {planning.fallback_reason}</div>
      )}
      {r.error && r.state !== 'SUCCEEDED' && (
        <div className="mb-4 rounded-md border border-err/30 bg-err/5 px-3 py-2 text-xs text-err">{String(r.error.message ?? '')}</div>
      )}

      <PlainLanguageCard exp={explanation.data ?? null} canExplain={!r.active} pending={explain.isPending}
        error={explain.error ?? explanation.error} onExplain={() => explain.mutate()}
        taskTitles={Object.fromEntries(r.tasks.map((t) => [t.task_key, t.title]))}
        taskStates={Object.fromEntries(r.tasks.map((t) => [t.task_key, t.state]))} onOpenTask={setSelected} />

      <Card title="Task graph" actions={<span className="text-xs text-muted">click a task to inspect · dashed = optional</span>}>
        <Dag tasks={r.tasks.map((t) => ({ key: t.task_key, title: t.title, depends_on: t.depends_on, required_capabilities: t.required_capabilities,
          state: t.state, optional: t.optional, agent: t.assigned_agent_key }))} selected={selected} onSelect={setSelected} />
      </Card>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card title="Tasks">
          <Table head={['Task', 'State', 'Agent', 'Attempts', 'Duration', 'Result']}>
            {r.tasks.map((t) => (
              <tr key={t.task_key} className="cursor-pointer hover:bg-elevated" onClick={() => setSelected(t.task_key)}>
                <td className={td + ' font-mono text-xs text-accent'}>{t.task_key}</td>
                <td className={td}><StateBadge state={t.state} /></td>
                <td className={td + ' font-mono text-[11px] text-fg-2'}>{t.assigned_agent_key ?? '—'}</td>
                <td className={td}>{t.attempt_count}</td>
                <td className={td + ' font-mono text-fg-2'}>{t.started_at ? duration(t.started_at, t.finished_at) : '—'}</td>
                <td className={td}><KindBadge kind={t.findings_kind} />{t.error && <span className="font-mono text-[11px] text-err">{String(t.error.code)}</span>}</td>
              </tr>
            ))}
          </Table>
        </Card>
        <Card title="Live events" actions={<span className="text-xs text-muted">{stream.events.length} events</span>}>
          <EventLog events={stream.events} height="h-96" />
        </Card>
      </div>
      {task && <TaskInspector runId={id} task={task} onClose={() => setSelected(null)}
        explanation={explanation.data?.explanation.tasks.find((t) => t.task_key === task.task_key)} />}
    </>
  );
}
