import { render, renderHook, screen, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../lib/api';
import { ms, num, pct, seconds } from '../lib/format';
import { useTheme } from '../lib/theme';
import { EventLog } from './EventLog';
import { ErrorBox, KindBadge, StateBadge } from './ui';

describe('provenance and state badges', () => {
  it('labels computed vs model-generated output', () => {
    render(<><KindBadge kind="computed" /><KindBadge kind="model_generated" /><KindBadge kind="mixed" /></>);
    expect(screen.getByText('computed')).toBeInTheDocument();
    expect(screen.getByText('model-generated')).toBeInTheDocument();
    expect(screen.getByText('computed + model')).toBeInTheDocument();
  });

  it('renders nothing when provenance is unknown', () => {
    const { container } = render(<KindBadge kind={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows the state, with a live dot only while running', () => {
    const { container, rerender } = render(<StateBadge state="RUNNING" />);
    expect(container.querySelector('.animate-pulse')).not.toBeNull();
    rerender(<StateBadge state="FAILED" />);
    expect(screen.getByText('FAILED')).toHaveClass('text-err');
    expect(container.querySelector('.animate-pulse')).toBeNull();
  });

  it('shows API error code and message', () => {
    render(<ErrorBox error={new ApiError(503, 'DATABASE_UNAVAILABLE', 'database is unavailable')} />);
    expect(screen.getByText('DATABASE_UNAVAILABLE')).toBeInTheDocument();
    expect(screen.getByText(/database is unavailable/)).toBeInTheDocument();
  });
});

describe('event log', () => {
  it('shows an empty state, then events with run links', () => {
    const { rerender } = render(<MemoryRouter><EventLog events={[]} showRun /></MemoryRouter>);
    expect(screen.getByText('No events yet.')).toBeInTheDocument();
    rerender(<MemoryRouter><EventLog showRun events={[{ type: 'event', seq: 7, run_id: 'abcdef1234', run_task_id: null,
      agent_id: null, event_type: 'TASK_FAILED', message: "'x' failed", payload: null,
      created_at: '2026-11-25T10:00:00Z' }]} /></MemoryRouter>);
    expect(screen.getByText('#7')).toBeInTheDocument();
    expect(screen.getByText('TASK_FAILED')).toHaveClass('text-err');
    expect(screen.getByRole('link', { name: 'abcdef12' })).toHaveAttribute('href', '/runs/abcdef1234');
  });
});

describe('formatting never invents numbers', () => {
  it('shows a dash for missing values', () => {
    for (const f of [ms, pct, seconds, num]) expect(f(null)).toBe('—');
  });
  it('formats durations, percentages and numbers', () => {
    expect(ms(0.5)).toBe('0.50 ms');
    expect(ms(250)).toBe('250 ms');
    expect(ms(3760)).toBe('3.76 s');
    expect(seconds(5.48)).toBe('5.48 s');
    expect(pct(0.9994)).toBe('99.9%');
    expect(num(21338)).toBe((21338).toLocaleString());
  });
});

describe('theme', () => {
  afterEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
    window.history.replaceState({}, '', '/');
  });

  it('defaults to Sand and falls back from retired themes', () => {
    localStorage.setItem('eaos-theme', 'ocean');
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe('sand');
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it('applies and remembers Charcoal; the URL wins over storage', () => {
    const { result } = renderHook(() => useTheme());
    act(() => result.current.setTheme('charcoal'));
    expect(document.documentElement.dataset.theme).toBe('charcoal');
    expect(localStorage.getItem('eaos-theme')).toBe('charcoal');
    window.history.replaceState({}, '', '/?theme=sand');
    expect(renderHook(() => useTheme()).result.current.theme).toBe('sand');
  });
});
