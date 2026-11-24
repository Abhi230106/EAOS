import React from 'react';
import ReactDOM from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom';
import './index.css';
import { Layout } from './components/Layout';
import { AuthGate } from './components/AuthGate';
import { Empty } from './components/ui';
import Overview from './pages/Overview';
import Agents from './pages/Agents';
import AgentDetail from './pages/AgentDetail';
import WorkflowBuilder from './pages/WorkflowBuilder';
import Runs from './pages/Runs';
import RunMonitor from './pages/RunMonitor';
import RoutingInspector from './pages/RoutingInspector';
import ContextArtifacts from './pages/ContextArtifacts';
import Observability from './pages/Observability';
import SettingsPage from './pages/Settings';

const queryClient = new QueryClient({
  // retry with growing waits (1 s, 2 s, 4 s) so a page opened while the API is still starting recovers by itself
  defaultOptions: { queries: { retry: 3, retryDelay: (n) => Math.min(1000 * 2 ** n, 8000), refetchOnWindowFocus: false, staleTime: 2_000 } },
});

function NotFound() {
  return <Empty>Page not found. <Link to="/" className="text-accent">Back to overview</Link></Empty>;
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthGate>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Overview />} />
            <Route path="agents" element={<Agents />} />
            <Route path="agents/:key" element={<AgentDetail />} />
            <Route path="workflows/new" element={<WorkflowBuilder />} />
            <Route path="runs" element={<Runs />} />
            <Route path="runs/:id" element={<RunMonitor />} />
            <Route path="runs/:id/routing" element={<RoutingInspector />} />
            <Route path="routing" element={<RoutingInspector />} />
            <Route path="runs/:id/context" element={<ContextArtifacts />} />
            <Route path="context" element={<ContextArtifacts />} />
            <Route path="observability" element={<Observability />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
        </AuthGate>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);
