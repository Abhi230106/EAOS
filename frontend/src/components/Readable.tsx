import type { ReactNode } from 'react';
import { Sparkles } from 'lucide-react';
import { formatScalar, humanize, inline, type Explanation, type TaskExplanation } from '../lib/readable';
import { Button, ErrorBox, Json, StateBadge } from './ui';

const isPlain = (v: unknown) => v === null || ['string', 'number', 'boolean'].includes(typeof v);

/** An agent's findings as labelled rows and lists instead of raw JSON. Values are shown, never changed. */
export function ReadableFindings({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (isPlain(value)) return <span>{formatScalar('', value)}</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted">none</span>;
    if (value.every(isPlain) && value.join(', ').length < 120) return <span>{value.map((v) => formatScalar('', v)).join(', ')}</span>;
    return (
      <ul className="list-disc space-y-0.5 pl-5">
        {value.slice(0, 50).map((v, i) => <li key={i}>{isPlain(v) ? formatScalar('', v) : inline(v)}</li>)}
        {value.length > 50 && <li className="text-muted">… {value.length - 50} more (see raw output)</li>}
      </ul>
    );
  }
  const entries = Object.entries(value as Record<string, unknown>);
  if (depth >= 2) return <span className="font-mono text-xs">{inline(value)}</span>;
  return (
    <dl className={depth === 0 ? 'divide-y divide-line rounded-md border border-line' : 'space-y-1'}>
      {entries.map(([k, v]) => (
        <div key={k} className={depth === 0 ? 'grid grid-cols-[minmax(8rem,38%)_1fr] gap-3 px-3 py-1.5' : 'grid grid-cols-[minmax(6rem,40%)_1fr] gap-2'}>
          <dt className="text-fg-2">{humanize(k)}</dt>
          <dd className="min-w-0 break-words text-fg">{isPlain(v) ? formatScalar(k, v) : <ReadableFindings value={v} depth={depth + 1} />}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AiLabel() {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-model/50 px-1.5 py-0.5 text-[11px] text-model">
      <Sparkles className="h-3 w-3" />AI-written
    </span>
  );
}

/** The plain-language card on the run page: the explanation, or the button that asks the model for one. */
export function PlainLanguageCard({ exp, canExplain, pending, error, onExplain, taskTitles, taskStates, onOpenTask }: {
  exp: Explanation | null; canExplain: boolean; pending: boolean; error: unknown; onExplain: () => void;
  taskTitles: Record<string, string>; taskStates: Record<string, string>; onOpenTask: (key: string) => void;
}) {
  const header = (
    <span className="flex items-center gap-2">In plain language {exp && <AiLabel />}</span>
  );
  const action = (
    <Button variant={exp ? 'secondary' : 'primary'} onClick={onExplain} disabled={!canExplain || pending}>
      <Sparkles className="h-4 w-4" />
      {pending ? 'Writing the explanation (about 20-60 s)…' : exp ? 'Write it again' : 'Explain this run in plain language'}
    </Button>
  );
  return (
    <section className="mb-5 rounded-lg border border-line bg-surface">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-2.5">
        <h2 className="text-sm font-medium text-fg">{header}</h2>
        {action}
      </header>
      <div className="px-4 py-3 text-sm">
        <ErrorBox error={error} />
        {!exp && (
          <p className="text-fg-2">
            {canExplain
              ? 'The results below are exact but technical. Ask the local AI model to explain them for a non-technical reader: what was checked, what was found, why it matters and what to do next. It only rephrases the computed results, and every number it writes is checked against them.'
              : 'Available when the run has finished.'}
          </p>
        )}
        {exp && <ExplanationBody exp={exp} taskTitles={taskTitles} taskStates={taskStates} onOpenTask={onOpenTask} />}
      </div>
    </section>
  );
}

function ExplanationBody({ exp, taskTitles, taskStates, onOpenTask }: {
  exp: Explanation; taskTitles: Record<string, string>; taskStates: Record<string, string>; onOpenTask: (key: string) => void;
}) {
  const e = exp.explanation;
  return (
    <div className="space-y-3">
      <p className="text-base font-medium text-fg">{e.headline}</p>
      <p className="text-fg-2">{e.overview}</p>
      {e.next_steps.length > 0 && (
        <div>
          <div className="mb-1 text-xs uppercase tracking-wider text-muted">What to do next</div>
          <ol className="list-decimal space-y-0.5 pl-5 text-fg">{e.next_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        </div>
      )}
      <div>
        <div className="mb-1 text-xs uppercase tracking-wider text-muted">Step by step</div>
        <div className="divide-y divide-line rounded-md border border-line">
          {e.tasks.map((t) => (
            <button key={t.task_key} onClick={() => onOpenTask(t.task_key)}
              className="block w-full px-3 py-2 text-left hover:bg-elevated">
              <div className="flex flex-wrap items-center gap-2">
                {taskStates[t.task_key] && <StateBadge state={taskStates[t.task_key]} />}
                <span className="font-medium text-fg">{taskTitles[t.task_key] ?? t.task_key}</span>
              </div>
              <div className="mt-1 text-fg-2">{t.what_was_found}</div>
              <div className="text-xs text-muted">{t.why_it_matters}</div>
            </button>
          ))}
        </div>
      </div>
      <Provenance exp={exp} />
    </div>
  );
}

export function Provenance({ exp }: { exp: Explanation }) {
  return (
    <div className="space-y-1 text-xs text-muted">
      <p>{exp.disclaimer} Model: <span className="font-mono">{exp.model}</span>, {Math.round(exp.latency_ms / 1000)} s.</p>
      {exp.unverified_numbers.length > 0 && (
        <p className="text-warn">Numbers in this text not found in the computed results (do not rely on them): {exp.unverified_numbers.join(', ')}</p>
      )}
      {exp.tasks_not_explained.length > 0 && <p>Not explained by the model: {exp.tasks_not_explained.join(', ')}</p>}
    </div>
  );
}

/** The AI explanation of one task, for the task panel. */
export function TaskPlainLanguage({ te }: { te: TaskExplanation }): ReactNode {
  return (
    <div className="rounded-md border border-model/40 bg-model/5 px-3 py-2">
      <div className="mb-1 flex items-center gap-2"><AiLabel /><span className="text-xs text-muted">explanation of the computed result above</span></div>
      <p className="text-fg-2"><span className="text-muted">Checked: </span>{te.what_was_checked}</p>
      <p className="text-fg"><span className="text-muted">Found: </span>{te.what_was_found}</p>
      <p className="text-fg-2"><span className="text-muted">Why it matters: </span>{te.why_it_matters}</p>
    </div>
  );
}

export function RawJson({ value }: { value: unknown }) {
  return (
    <details className="rounded-md border border-line">
      <summary className="cursor-pointer px-3 py-1.5 text-xs text-muted">Raw output (JSON, for engineers and other tools)</summary>
      <div className="p-2"><Json value={value} maxHeight="max-h-[28rem]" /></div>
    </details>
  );
}
