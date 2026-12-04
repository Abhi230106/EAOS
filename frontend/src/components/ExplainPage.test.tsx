import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ExplainPage } from './ExplainPage';

const mount = (facts: unknown) =>
  render(<QueryClientProvider client={new QueryClient()}><ExplainPage topic="overview" what="this overview" facts={facts} /></QueryClientProvider>);

afterEach(() => vi.restoreAllMocks());

describe('ExplainPage (D-35)', () => {
  it('sends the page figures and shows the labelled explanation', async () => {
    const reply = {
      findings_kind: 'model_generated', topic: 'overview', model: 'qwen', latency_ms: 4000, generated_at: '',
      disclaimer: 'Written by an AI model from the figures on this page.', unverified_numbers: ['7'],
      explanation: { headline: 'The system is healthy.', points: ['48 agents are online.', 'Most tasks succeed.'],
        terms: [{ term: 'p50', meaning: 'the typical time' }] },
    };
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(reply), { status: 200 }));
    mount({ agents: 48 });
    fireEvent.click(screen.getByRole('button', { name: /Explain this overview in plain language/ }));
    expect(await screen.findByText('The system is healthy.')).toBeInTheDocument();
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/v1\/explain$/);
    expect(JSON.parse(String(init?.body))).toEqual({ topic: 'overview', facts: { agents: 48 } });
    expect(screen.getByText('AI-written')).toBeInTheDocument();
    expect(screen.getByText('the typical time')).toBeInTheDocument();
    expect(screen.getByText(/not found on the page.*: 7/)).toBeInTheDocument();
  });

  it('waits until the page has its figures', async () => {
    mount(undefined);
    await waitFor(() => expect(screen.getByRole('button', { name: /Explain/ })).toBeDisabled());
  });
});
