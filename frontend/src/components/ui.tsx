import type { ReactNode } from 'react';
import { ApiError } from '../lib/api';
import type { FindingsKind } from '../lib/types';

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(' ');
}

const STATE_STYLE: Record<string, string> = {
  SUCCEEDED: 'text-ok border-ok/40 bg-ok/10',
  ONLINE: 'text-ok border-ok/40 bg-ok/10',
  RUNNING: 'text-accent border-accent/40 bg-accent/10',
  READY: 'text-accent border-accent/30 bg-accent/5',
  RETRYING: 'text-warn border-warn/40 bg-warn/10',
  PARTIALLY_SUCCEEDED: 'text-warn border-warn/40 bg-warn/10',
  DEGRADED: 'text-warn border-warn/40 bg-warn/10',
  FAILED: 'text-err border-err/40 bg-err/10',
  TIMED_OUT: 'text-err border-err/40 bg-err/10',
  OFFLINE: 'text-err border-err/40 bg-err/10',
  BLOCKED: 'text-muted border-line-strong bg-line/30',
  CANCELLED: 'text-muted border-line-strong bg-line/30',
  DISABLED: 'text-muted border-line-strong bg-line/30',
  PENDING: 'text-fg-2 border-line-strong bg-transparent',
};

export function StateBadge({ state }: { state: string }) {
  return (
    <span className={cx('inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11px] tracking-wide',
      STATE_STYLE[state] ?? 'text-fg-2 border-line-strong')}>
      {state === 'RUNNING' && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />}
      {state}
    </span>
  );
}

const KIND: Record<FindingsKind, [string, string]> = {
  computed: ['computed', 'text-accent border-accent/40'],
  model_generated: ['model-generated', 'text-model border-model/50'],
  mixed: ['computed + model', 'text-model border-model/40'],
};

/** Provenance label: every agent output says whether its content was computed or model-generated. */
export function KindBadge({ kind }: { kind: FindingsKind | null | undefined }) {
  if (!kind) return null;
  const [label, style] = KIND[kind];
  return <span className={cx('rounded border px-1.5 py-0.5 text-[11px]', style)}>{label}</span>;
}

export function Card({ title, actions, children, className }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    // min-w-0: inside a grid, let the card shrink so wide content (tables, JSON) scrolls inside it
    <section className={cx('min-w-0 rounded-lg border border-line bg-surface', className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <h2 className="text-sm font-medium text-fg">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: string; tone?: 'ok' | 'warn' | 'err' }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3" title={hint}>
      <div className="text-xs uppercase tracking-wider text-muted">{label}</div>
      <div className={cx('mt-1 font-mono text-2xl', tone === 'ok' && 'text-ok', tone === 'warn' && 'text-warn', tone === 'err' && 'text-err')}>
        {value}
      </div>
      {hint && <div className="mt-1 truncate text-[11px] text-muted">{hint}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-fg">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-fg-2">{subtitle}</p>}
      </div>
      <div className="flex items-center gap-2">{actions}</div>
    </div>
  );
}

export function Button({ children, variant = 'secondary', className, ...props }:
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'danger' }) {
  return (
    <button
      {...props}
      className={cx('inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm transition disabled:cursor-not-allowed disabled:opacity-40',
        variant === 'primary' && 'border-accent/60 bg-accent/15 text-accent hover:bg-accent/25',
        variant === 'secondary' && 'border-line-strong bg-elevated text-fg-2 hover:text-fg hover:border-accent-dim',
        variant === 'danger' && 'border-err/50 bg-err/10 text-err hover:bg-err/20', className)}
    >
      {children}
    </button>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  return (
    <div className="rounded-md border border-err/40 bg-err/10 px-3 py-2 text-sm text-err">
      {e.code && <span className="mr-2 font-mono text-xs">{e.code}</span>}
      {e.message ?? String(error)}
    </div>
  );
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return <div className="py-6 text-center text-sm text-muted">{label}…</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-md border border-dashed border-line px-4 py-6 text-center text-sm text-muted">{children}</div>;
}

export function Json({ value, maxHeight = 'max-h-96' }: { value: unknown; maxHeight?: string }) {
  return (
    <pre className={cx('overflow-auto rounded-md border border-line bg-bg p-3 font-mono text-xs leading-relaxed text-fg-2', maxHeight)}>
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs uppercase tracking-wider text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls =
  'w-full rounded-md border border-line-strong bg-bg px-3 py-2 text-sm text-fg placeholder:text-muted focus:border-accent-dim focus:outline-none';

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line text-xs uppercase tracking-wider text-muted">
            {head.map((h, i) => <th key={i} className="px-3 py-2 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

export const td = 'px-3 py-2 align-top';
