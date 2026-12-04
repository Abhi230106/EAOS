import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ScenarioPicker } from './ScenarioPicker';

const list = [
  { id: 's01', category: 'Production incidents', title: 'Payments outage', objective: 'Investigate', planner: 'rule', bundles: ['production_incident'], dataset: null },
  { id: 's33', category: 'Access and compliance', title: 'Privileged accounts without MFA', objective: 'Find MFA gaps', planner: 'rule', bundles: ['access_review'], dataset: null },
];
const full = (id: string) => ({ ...list.find((s) => s.id === id), artifacts: { 'iam_users.csv': 'a,b' }, dataset_csv: null, ground_truth: ['x'], synthetic: true });
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

function mockApi(reading?: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const u = String(url);
    if (u.endsWith('/scenarios')) return json(list);
    if (u.endsWith('/scenarios/interpret')) return json(reading);
    const id = u.split('/').pop()!;
    return json(full(id));
  });
}
const mount = () => {
  const p = { onChoose: vi.fn(), onClear: vi.fn(), onObjective: vi.fn() };
  render(<QueryClientProvider client={new QueryClient()}><ScenarioPicker {...p} /></QueryClientProvider>);
  return p;
};

afterEach(() => vi.restoreAllMocks());

describe('ScenarioPicker (D-36)', () => {
  it('groups scenarios by category and loads the chosen one', async () => {
    mockApi();
    const p = mount();
    await screen.findByRole('option', { name: 'Payments outage' });
    expect(screen.getByRole('group', { name: 'Access and compliance' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Scenario'), { target: { value: 's33' } });
    await waitFor(() => expect(p.onChoose).toHaveBeenCalled());
    expect(p.onChoose.mock.calls[0][0]).toMatchObject({ objective: 'Find MFA gaps', planner: 'rule' });
  });

  it('sends a typed request to the model and loads the matched scenario with the AI planner', async () => {
    const fetch = mockApi({ findings_kind: 'model_generated', request: 'admins without 2fa', scenario_id: 's33',
      scenario_title: 'Privileged accounts without MFA', objective: 'Find privileged accounts without MFA',
      reason: 'It asks about MFA.', rejected_scenario_id: null, model: 'qwen', latency_ms: 1, disclaimer: 'Matched by an AI model.' });
    const p = mount();
    fireEvent.change(screen.getByLabelText('Describe what you need'), { target: { value: 'admins without 2fa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Understand with AI' }));
    await waitFor(() => expect(p.onChoose).toHaveBeenCalled());
    const call = fetch.mock.calls.find(([u]) => String(u).endsWith('/interpret'))!;
    expect(JSON.parse(String(call[1]?.body))).toEqual({ request: 'admins without 2fa' });
    expect(p.onChoose.mock.calls[0][0]).toMatchObject({ objective: 'Find privileged accounts without MFA', planner: 'auto' });
    expect(screen.getByTestId('ai-reading')).toHaveTextContent('AI-written');
    expect(screen.getByTestId('ai-reading')).toHaveTextContent('It asks about MFA.');
  });

  it('says so when nothing matches and still hands over the objective', async () => {
    mockApi({ findings_kind: 'model_generated', request: 'plan a holiday', scenario_id: null, scenario_title: null,
      objective: 'Plan a holiday', reason: 'No scenario is about travel.', rejected_scenario_id: null, model: 'qwen',
      latency_ms: 1, disclaimer: 'd' });
    const p = mount();
    fireEvent.change(screen.getByLabelText('Describe what you need'), { target: { value: 'plan a holiday' } });
    fireEvent.click(screen.getByRole('button', { name: 'Understand with AI' }));
    await screen.findByText(/No ready-made scenario fits/);
    expect(p.onChoose).not.toHaveBeenCalled();
    expect(p.onObjective).toHaveBeenCalledWith('Plan a holiday');
  });
});
