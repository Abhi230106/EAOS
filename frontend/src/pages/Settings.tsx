import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { Card, ErrorBox, Json, Loading, PageHeader, StateBadge } from '../components/ui';

type S = {
  environment: string; database: { reachable: boolean; revision: string | null };
  selection: { weights: Record<string, number>; history_window: number; prior: { alpha: number; beta: number } };
  llm: { default_provider: string; timeout_s: number; max_attempts: number; ollama: { base_url: string; model: string };
    cloud: { configured: boolean; base_url: string; model: string | null } };
  telemetry: { otel_exporter: string; log_format: string; log_level: string }; cors_origins: string[]; source: string;
};

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="grid grid-cols-[200px_1fr] gap-3 border-b border-line py-2 text-sm"><dt className="text-muted">{k}</dt><dd className="font-mono text-fg-2">{v}</dd></div>;
}

export default function SettingsPage() {
  const q = useQuery({ queryKey: ['settings'], queryFn: api.settings });
  const s = q.data as S | undefined;
  return (
    <>
      <PageHeader title="Settings" subtitle="Effective configuration of the running API (read-only). Change values in backend/.env and restart; secrets are never shown." />
      <ErrorBox error={q.error} />
      {!s ? <Loading /> : (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card title="Runtime">
            <dl>
              <Row k="Environment" v={s.environment} />
              <Row k="Database" v={<>{s.database.reachable ? <StateBadge state="ONLINE" /> : <StateBadge state="OFFLINE" />} <span className="ml-2">revision {s.database.revision ?? '—'}</span></>} />
              <Row k="Tracing exporter" v={s.telemetry.otel_exporter} />
              <Row k="Logging" v={`${s.telemetry.log_level} · ${s.telemetry.log_format}`} />
              <Row k="CORS origins" v={s.cors_origins.join(', ')} />
            </dl>
          </Card>
          <Card title="Routing policy">
            <dl>
              {Object.entries(s.selection.weights).map(([k, v]) => <Row key={k} k={`weight · ${k}`} v={v.toFixed(2)} />)}
              <Row k="History window" v={`last ${s.selection.history_window} attempts per agent`} />
              <Row k="Reliability prior" v={`Beta(${s.selection.prior.alpha}, ${s.selection.prior.beta})`} />
            </dl>
            <p className="mt-2 text-xs text-muted">Weights can be overridden per run in the Workflow Builder.</p>
          </Card>
          <Card title="Model gateway">
            <dl>
              <Row k="Default provider" v={s.llm.default_provider} />
              <Row k="Ollama" v={`${s.llm.ollama.base_url} · ${s.llm.ollama.model}`} />
              <Row k="Cloud provider" v={s.llm.cloud.configured ? `${s.llm.cloud.base_url} · ${s.llm.cloud.model ?? 'no default model'}` : 'not configured (local-only mode)'} />
              <Row k="Timeout / attempts" v={`${s.llm.timeout_s} s · ${s.llm.max_attempts}`} />
            </dl>
          </Card>
          <Card title="Raw"><Json value={s} maxHeight="max-h-80" /></Card>
        </div>
      )}
    </>
  );
}
