import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Agent } from '../lib/types';
import { FaultCard } from './AgentDetail';

const agent = (fault: Agent['fault'] = null) => ({ agent_key: 'agent-x-2', fault } as Agent);
const mount = (a: Agent) =>
  render(<QueryClientProvider client={new QueryClient()}><FaultCard agent={a} /></QueryClientProvider>);

afterEach(() => vi.restoreAllMocks());

describe('FaultCard (D-32)', () => {
  it('sends the failure rate as a fraction and the added latency', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(agent()), { status: 200 }));
    mount(agent());
    expect(screen.getByText('off')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Added latency ms'), { target: { value: '200' } });
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toMatch(/\/api\/v1\/agents\/agent-x-2\/fault$/);
    expect(init?.method).toBe('PUT');
    expect(JSON.parse(String(init?.body))).toEqual({ failure_rate: 0.5, latency_ms: 200 });
  });

  it('shows an active fault and clears it', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(agent()), { status: 200 }));
    mount(agent({ failure_rate: 0.7, latency_ms: 0, set_by: 'admin', set_at: null }));
    expect(screen.getByText(/active: 70% failures/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(fetch.mock.calls[0][1]?.method).toBe('DELETE');
  });
});
