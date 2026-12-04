import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { RequestInterpretation, Scenario, ScenarioSummary } from '../lib/types';
import { Button, ErrorBox, Field, inputCls } from './ui';
import { AiLabel } from './Readable';

/** What the builder receives when a scenario is chosen or a typed request is understood. */
export interface ScenarioChoice {
  scenario: Scenario;
  objective: string;
  planner: 'rule' | 'auto';
}

function groupByCategory(list: ScenarioSummary[]): [string, ScenarioSummary[]][] {
  const groups = new Map<string, ScenarioSummary[]>();
  for (const s of list) groups.set(s.category, [...(groups.get(s.category) ?? []), s]);
  return [...groups.entries()];
}

/** Pick one of the ready-made scenarios, or describe the need in words and let the model match it (D-36). */
export function ScenarioPicker({ onChoose, onClear, onObjective }: {
  onChoose: (c: ScenarioChoice) => void; onClear: () => void; onObjective: (objective: string) => void;
}) {
  const scenarios = useQuery({ queryKey: ['scenarios'], queryFn: api.scenarios });
  const [selected, setSelected] = useState('');
  const [request, setRequest] = useState('');
  const [reading, setReading] = useState<RequestInterpretation | null>(null);
  const [loadError, setLoadError] = useState<Error | null>(null);

  const pick = async (id: string) => {
    setSelected(id); setReading(null); setLoadError(null);
    if (!id) { onClear(); return; }
    try {
      const s = await api.scenario(id);
      onChoose({ scenario: s, objective: s.objective, planner: s.planner });
    } catch (e) { setLoadError(e as Error); }
  };

  const understand = useMutation({
    mutationFn: () => api.interpretRequest(request),
    onSuccess: async (r) => {
      setReading(r); setLoadError(null);
      if (!r.scenario_id) { setSelected(''); onClear(); onObjective(r.objective); return; }
      setSelected(r.scenario_id);
      try {
        const s = await api.scenario(r.scenario_id);
        // The model chose the data; its restated objective is planned by the AI planner and still validated.
        onChoose({ scenario: s, objective: r.objective, planner: 'auto' });
      } catch (e) { setLoadError(e as Error); }
    },
  });

  const count = scenarios.data?.length ?? 0;
  return (
    <div className="space-y-4">
      <Field label={`Scenario (${count} ready-made, synthetic sample data)`}
        hint="Loads an objective and the input files it needs. Planted problems are listed below.">
        <select aria-label="Scenario" className={inputCls} value={selected} onChange={(e) => pick(e.target.value)}>
          <option value="">— none —</option>
          {groupByCategory(scenarios.data ?? []).map(([cat, list]) => (
            <optgroup key={cat} label={cat}>
              {list.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
            </optgroup>
          ))}
        </select>
        {scenarios.error && <p className="mt-1 text-xs text-err">Could not load scenarios: {(scenarios.error as Error).message}</p>}
      </Field>

      <Field label="…or describe what you need" hint="In your own words. The AI picks the matching data and writes a clear objective for you to check.">
        <textarea aria-label="Describe what you need" className={inputCls + ' h-16'} value={request} maxLength={2000}
          placeholder="e.g. who still has admin access but no two-factor login?"
          onChange={(e) => setRequest(e.target.value)} />
        <Button className="mt-2" disabled={!request.trim() || understand.isPending} onClick={() => understand.mutate()}>
          {understand.isPending ? 'Reading your request (~5–20 s)…' : 'Understand with AI'}
        </Button>
      </Field>
      <ErrorBox error={understand.error ?? loadError} />

      {reading && (
        <div className="rounded-md border border-model/40 bg-model/5 px-3 py-2 text-sm text-fg-2" data-testid="ai-reading">
          <div className="mb-1 flex items-center gap-2"><AiLabel /><span className="text-xs text-muted">{reading.model}</span></div>
          {reading.scenario_id ? (
            <p>Matched: <b className="text-fg">{reading.scenario_title}</b>. Its files are loaded, the objective below
              was rewritten from your request, and the planner is set to <b>auto</b>.</p>
          ) : (
            <p>No ready-made scenario fits this request{reading.rejected_scenario_id ? ' (the model named a scenario that does not exist; ignored)' : ''}.
              Upload your own files below and use this objective: <i>{reading.objective}</i></p>
          )}
          <p className="mt-1 text-xs">Why: {reading.reason}</p>
          <p className="mt-1 text-[11px] text-muted">{reading.disclaimer}</p>
        </div>
      )}
    </div>
  );
}
