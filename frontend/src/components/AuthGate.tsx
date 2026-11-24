import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { GitBranch, KeyRound } from 'lucide-react';
import { api } from '../lib/api';
import { UNAUTHORIZED_EVENT, getApiKey, setApiKey } from '../lib/auth';
import { Button, ErrorBox, inputCls } from './ui';

interface Session { principal: string | null; authRequired: boolean; signOut: () => void }
const SessionContext = createContext<Session>({ principal: null, authRequired: false, signOut: () => {} });
export const useSession = () => useContext(SessionContext);

type State =
  | { phase: 'checking' }
  | { phase: 'signed-out'; reason?: string }
  | { phase: 'ready'; principal: string | null; authRequired: boolean }
  | { phase: 'unreachable'; message: string };

/** Shows the sign-in screen when the API requires a key; otherwise renders the app. */
export function AuthGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<State>({ phase: 'checking' });

  const check = useCallback(async (reason?: string) => {
    try {
      const status = await api.authStatus();
      if (!status.auth_required) return setState({ phase: 'ready', principal: null, authRequired: false });
      if (!getApiKey()) return setState({ phase: 'signed-out', reason });
      const me = await api.whoami();
      setState({ phase: 'ready', principal: me.principal, authRequired: true });
    } catch (e) {
      const err = e as { status?: number; message?: string };
      if (err.status === 401) { setApiKey(null); setState({ phase: 'signed-out', reason: 'That key was not accepted.' }); }
      else if (err.status === 429) setState({ phase: 'signed-out', reason: 'Too many failed attempts. Wait a minute and try again.' });
      else setState({ phase: 'unreachable', message: err.message ?? String(e) });
    }
  }, []);

  useEffect(() => { check(); }, [check]);
  useEffect(() => {
    const onUnauthorized = () => {
      if (!getApiKey()) return;
      setApiKey(null);
      qc.clear();
      setState({ phase: 'signed-out', reason: 'Your key was rejected by the server. Please sign in again.' });
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [qc]);

  const signOut = useCallback(() => {
    setApiKey(null);
    qc.clear();
    setState({ phase: 'signed-out' });
  }, [qc]);

  if (state.phase === 'checking') return <div className="p-10 text-center text-sm text-muted">Connecting…</div>;
  if (state.phase === 'unreachable') {
    return (
      <Centered>
        <ErrorBox error={{ code: 'NETWORK', message: state.message }} />
        <Button className="mt-4" onClick={() => check()}>Retry</Button>
      </Centered>
    );
  }
  if (state.phase === 'signed-out') {
    return <SignIn reason={state.reason} onSubmit={(key) => { setApiKey(key); qc.clear(); return check('That key was not accepted.'); }} />;
  }
  return (
    <SessionContext.Provider value={{ principal: state.principal, authRequired: state.authRequired, signOut }}>
      {children}
    </SessionContext.Provider>
  );
}

function Centered({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <div className="w-full max-w-sm rounded-lg border border-line bg-surface p-6">{children}</div>
    </div>
  );
}

function SignIn({ reason, onSubmit }: { reason?: string; onSubmit: (key: string) => Promise<void> }) {
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  return (
    <Centered>
      <div className="mb-5 flex items-center gap-2">
        <GitBranch className="h-5 w-5 text-accent" />
        <div>
          <div className="font-semibold">EAOS</div>
          <div className="text-xs text-muted">Sign in with an API key</div>
        </div>
      </div>
      <form onSubmit={async (e) => { e.preventDefault(); setBusy(true); await onSubmit(key.trim()); setBusy(false); }}>
        <label className="mb-1 block text-xs uppercase tracking-wider text-muted" htmlFor="api-key">API key</label>
        <input id="api-key" type="password" autoComplete="current-password" autoFocus className={inputCls}
          value={key} onChange={(e) => setKey(e.target.value)} />
        {reason && <p role="alert" className="mt-2 text-xs text-err">{reason}</p>}
        <Button type="submit" variant="primary" className="mt-4 w-full justify-center" disabled={!key.trim() || busy}>
          <KeyRound className="h-4 w-4" />{busy ? 'Checking…' : 'Sign in'}
        </Button>
      </form>
      <p className="mt-4 text-xs text-muted">
        Keys are set by the operator in <code className="font-mono">EAOS_API_KEYS</code>. The key is kept for this browser tab
        only and is sent with every request.
      </p>
    </Centered>
  );
}
