import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity, Bot, Gauge, GitBranch, Layers, LogOut, Moon, PlayCircle, Route as RouteIcon, Settings, Sun, Workflow,
} from 'lucide-react';
import { api } from '../lib/api';
import { cx } from './ui';
import { ErrorBoundary } from './ErrorBoundary';
import { useSession } from './AuthGate';
import { useTheme, type Theme } from '../lib/theme';

const NAV = [
  { to: '/', label: 'Overview', icon: Gauge, end: true },
  { to: '/agents', label: 'Agents', icon: Bot },
  { to: '/workflows/new', label: 'Workflow Builder', icon: Workflow },
  { to: '/runs', label: 'Execution Monitor', icon: PlayCircle },
  { to: '/routing', label: 'Routing Inspector', icon: RouteIcon },
  { to: '/context', label: 'Context & Artifacts', icon: Layers },
  { to: '/observability', label: 'Observability', icon: Activity },
  { to: '/settings', label: 'Settings', icon: Settings },
];

function BackendStatus() {
  const ready = useQuery({ queryKey: ['ready'], queryFn: api.ready, refetchInterval: 10_000, retry: false });
  const ok = ready.data?.status === 'ready';
  const label = ready.isLoading ? 'checking' : ok ? 'API + database ready' : ready.error ? 'API unreachable' : 'database unavailable';
  return (
    <div className="flex items-center gap-2 text-xs text-fg-2" title={JSON.stringify(ready.data?.checks ?? ready.error?.message ?? '')}>
      <span className={cx('h-2 w-2 rounded-full', ready.isLoading ? 'bg-muted' : ok ? 'bg-ok' : 'bg-err')} />
      {label}
    </div>
  );
}

function SessionInfo() {
  const { principal, authRequired, signOut } = useSession();
  if (!authRequired) {
    return <div className="text-[11px] text-warn" title="No API keys configured (development mode)">Authentication disabled</div>;
  }
  return (
    <div className="flex items-center justify-between text-xs text-fg-2">
      <span>Signed in as <span className="font-mono text-fg">{principal}</span></span>
      <button onClick={signOut} className="text-muted hover:text-fg" aria-label="Sign out" title="Sign out"><LogOut className="h-4 w-4" /></button>
    </div>
  );
}

function ThemeSwitch() {
  const { theme, setTheme } = useTheme();
  const opts: [Theme, string, typeof Sun][] = [['sand', 'Light', Sun], ['charcoal', 'Dark', Moon]];
  return (
    <div className="grid grid-cols-2 gap-1 rounded-md border border-line p-0.5" role="radiogroup" aria-label="Colour theme">
      {opts.map(([value, label, Icon]) => (
        <button key={value} role="radio" aria-checked={theme === value} onClick={() => setTheme(value)}
          className={cx('flex items-center justify-center gap-1.5 rounded px-2 py-1 text-xs',
            theme === value ? 'bg-elevated text-fg shadow-sm' : 'text-muted hover:text-fg')}>
          <Icon className="h-3.5 w-3.5" />{label}
        </button>
      ))}
    </div>
  );
}

export function Layout() {
  const { pathname } = useLocation();
  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-r border-line bg-surface">
        <div className="flex items-center gap-2 border-b border-line px-4 py-4">
          <GitBranch className="h-5 w-5 text-accent" />
          <div>
            <div className="text-sm font-semibold tracking-wide">EAOS</div>
            <div className="text-[11px] text-muted">Agent orchestration control plane</div>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 p-2">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => cx('flex items-center gap-2.5 rounded-md px-3 py-2 text-sm',
                isActive ? 'bg-accent/10 text-accent' : 'text-fg-2 hover:bg-elevated hover:text-fg')}>
              <Icon className="h-4 w-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-3 border-t border-line px-4 py-3">
          <ThemeSwitch />
          <SessionInfo />
          <BackendStatus />
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-7xl px-6 py-6"><ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary></div>
      </main>
    </div>
  );
}
