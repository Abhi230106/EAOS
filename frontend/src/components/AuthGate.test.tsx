import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthGate, useSession } from './AuthGate';

const GOOD = 'good-key-aaaaaaaaaaaaaaaaaaaaaaa';

function serve(authRequired: boolean) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith('/auth/status')) return new Response(JSON.stringify({ auth_required: authRequired }), { status: 200 });
    if (url.endsWith('/auth/whoami')) {
      const auth = (init?.headers as Record<string, string> | undefined)?.Authorization;
      return auth === `Bearer ${GOOD}`
        ? new Response(JSON.stringify({ principal: 'alice', authenticated: true }), { status: 200 })
        : new Response(JSON.stringify({ error: { code: 'UNAUTHORIZED', message: 'missing or invalid API key' } }), { status: 401 });
    }
    return new Response('{}', { status: 404 });
  });
}

function Who() {
  const { principal, authRequired } = useSession();
  return <div>app for {authRequired ? principal : 'everyone'}</div>;
}

function mount() {
  return render(<QueryClientProvider client={new QueryClient()}><AuthGate><Who /></AuthGate></QueryClientProvider>);
}

afterEach(() => { vi.restoreAllMocks(); sessionStorage.clear(); });

describe('AuthGate', () => {
  it('renders the app directly when the server does not require a key', async () => {
    serve(false);
    mount();
    expect(await screen.findByText('app for everyone')).toBeInTheDocument();
  });

  it('asks for a key, rejects a wrong one and accepts the right one', async () => {
    serve(true);
    mount();
    const input = await screen.findByLabelText('API key');
    fireEvent.change(input, { target: { value: 'wrong-key-bbbbbbbbbbbbbbbbbbbb' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('not accepted');
    expect(sessionStorage.getItem('eaos-api-key')).toBeNull();
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: GOOD } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText('app for alice')).toBeInTheDocument();
    expect(sessionStorage.getItem('eaos-api-key')).toBe(GOOD);
  });

  it('returns to sign-in when the server later rejects the key', async () => {
    serve(true);
    sessionStorage.setItem('eaos-api-key', GOOD);
    mount();
    await screen.findByText('app for alice');
    window.dispatchEvent(new Event('eaos:unauthorized'));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('rejected'));
    expect(sessionStorage.getItem('eaos-api-key')).toBeNull();
  });
});
