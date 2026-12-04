// Human-readable views of agent outputs (D-33). Formatting only: no value is changed or invented.
import type { Run } from './types';

export interface TaskExplanation {
  task_key: string; what_was_checked: string; what_was_found: string; why_it_matters: string;
}
export interface Explanation {
  findings_kind: 'model_generated';
  explanation: { headline: string; overview: string; next_steps: string[]; tasks: TaskExplanation[] };
  tasks_not_explained: string[];
  unverified_numbers: string[];
  model: string; provider: string; latency_ms: number; generated_at: string; disclaimer: string;
}

const WORDS: Record<string, string> = {
  p50: 'median', p90: '90th percentile', p95: '95th percentile', api: 'API', sod: 'separation of duties',
  mfa: 'MFA', slo: 'SLO', dora: 'DORA', id: 'ID', ms: 'ms', pct: '%', usd: 'USD', iam: 'IAM',
};

/** "failing_tests" -> "Failing tests", "lead_time_hours" -> "Lead time hours". */
export function humanize(key: string): string {
  const words = key.replace(/([a-z])([A-Z])/g, '$1 $2').split(/[_\s]+/).filter(Boolean)
    .map((w) => WORDS[w.toLowerCase()] ?? (/^[A-Z0-9]{2,}$/.test(w) ? w : w.toLowerCase()));  // keep HIGH, CRITICAL
  const s = words.join(' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** A share between 0 and 1 under a key that says so is shown as a percentage; everything else as given. */
export function formatScalar(key: string, v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') {
    if (/(rate|share|ratio)$/i.test(key) && v >= 0 && v <= 1) return `${(v * 100).toFixed(1).replace(/\.0$/, '')}%`;
    return Number.isInteger(v) ? v.toLocaleString('en-US') : String(Math.round(v * 1000) / 1000);
  }
  return String(v);
}

const isPlain = (v: unknown) => v === null || ['string', 'number', 'boolean'].includes(typeof v);

/** One line for an object inside a list, e.g. {user: "bob", conflict: [...]} -> "user: bob · conflict: a, b". */
export function inline(o: unknown): string {
  if (isPlain(o)) return formatScalar('', o);
  if (Array.isArray(o)) return o.map(inline).join(', ');
  return Object.entries(o as Record<string, unknown>)
    .map(([k, v]) => `${humanize(k).toLowerCase()}: ${isPlain(v) ? formatScalar(k, v) : inline(v)}`).join(' · ');
}

/** Flattened "Label: value" lines for the Markdown report (two levels deep). */
export function findingLines(findings: unknown, prefix = '', depth = 0): string[] {
  if (!findings || typeof findings !== 'object' || Array.isArray(findings)) return [];
  const out: string[] = [];
  for (const [k, v] of Object.entries(findings as Record<string, unknown>)) {
    const label = prefix ? `${prefix} › ${humanize(k)}` : humanize(k);
    if (isPlain(v)) out.push(`${label}: ${formatScalar(k, v)}`);
    else if (Array.isArray(v)) out.push(`${label}: ${v.length ? v.map(inline).join('; ') : 'none'}`);
    else if (depth < 1) out.push(...findingLines(v, label, depth + 1));
    else out.push(`${label}: ${inline(v)}`);
  }
  return out;
}

/** A self-contained Markdown report of a run: computed results first-class, AI text clearly marked. */
export function reportMarkdown(run: Run, exp: Explanation | null): string {
  const lines: string[] = [
    `# EAOS run report`, '',
    `**Objective:** ${run.objective}`, '',
    `**Result:** ${run.state} · started ${run.started_at ?? '—'} · finished ${run.finished_at ?? '—'} · planner ${run.planner}`, '',
  ];
  if (exp) {
    const e = exp.explanation;
    lines.push('## Plain-language summary (AI-written)', '', `**${e.headline}**`, '', e.overview, '');
    if (e.next_steps.length) lines.push('**Suggested next steps**', '', ...e.next_steps.map((s, i) => `${i + 1}. ${s}`), '');
    lines.push(`> ${exp.disclaimer} Model: ${exp.model}.`, '');
    if (exp.unverified_numbers.length) lines.push(`> Unverified numbers in this text: ${exp.unverified_numbers.join(', ')}.`, '');
  }
  lines.push('## Results by step (computed by the agents)', '');
  for (const t of run.tasks) {
    const out = (t.output ?? {}) as { summary?: string; findings?: unknown };
    lines.push(`### ${t.title} (${t.task_key}): ${t.state}`, '');
    if (out.summary) lines.push(out.summary, '');
    if (t.error?.message) lines.push(`Error: ${t.error.message}`, '');
    const te = exp?.explanation.tasks.find((x) => x.task_key === t.task_key);
    if (te) lines.push(`*In plain language (AI-written):* ${te.what_was_found} ${te.why_it_matters}`, '');
    const f = findingLines(out.findings);
    if (f.length) lines.push(...f.map((l) => `- ${l}`), '');
  }
  lines.push('---', 'Computed results come from the agents\' own calculations on the supplied files. Text marked',
    'AI-written was produced by a language model from those results and is checked against them.', '');
  return lines.join('\n');
}

export type PageTopic = 'overview' | 'plan' | 'routing' | 'agent' | 'observability' | 'context' | 'agents';
export interface PageExplanation {
  findings_kind: 'model_generated'; topic: PageTopic; model: string; latency_ms: number; generated_at: string;
  disclaimer: string; unverified_numbers: string[];
  explanation: { headline: string; points: string[]; terms: { term: string; meaning: string }[] };
}

export function downloadText(name: string, text: string, type = 'text/markdown') {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}
