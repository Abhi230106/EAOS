import { Component, type ReactNode } from 'react';

/** Keeps a crashing screen from blanking the whole app; shows the error instead. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="rounded-md border border-err/40 bg-err/10 p-4 text-sm text-err">
        <div className="font-medium">This screen failed to render.</div>
        <pre className="mt-2 whitespace-pre-wrap font-mono text-xs">{this.state.error.message}</pre>
        <button className="mt-3 text-xs underline" onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    );
  }
}
