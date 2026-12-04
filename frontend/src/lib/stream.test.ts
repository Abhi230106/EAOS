import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useEventStream } from './stream';

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  closed = false;
  constructor(public url: string, public protocols?: string[]) { FakeSocket.all.push(this); }
  open() { this.onopen?.(); }
  send(msg: object) { this.onmessage?.({ data: JSON.stringify(msg) }); }
  drop(code = 1006) { this.onclose?.({ code }); }
  close() { this.closed = true; }
}

const ev = (seq: number, type = 'TASK_STARTED') =>
  ({ type: 'event', seq, run_id: 'r1', run_task_id: null, agent_id: null, event_type: type, message: '', payload: null,
     created_at: '2026-11-25T00:00:00Z' });

beforeEach(() => {
  FakeSocket.all = [];
  vi.stubGlobal('WebSocket', FakeSocket);
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('useEventStream', () => {
  it('sends the API key in the handshake subprotocols, never in the URL', () => {
    sessionStorage.setItem('eaos-api-key', 'secret-key-123');
    renderHook(() => useEventStream('r1', 0));
    const s = FakeSocket.all[0];
    expect(s.protocols).toEqual(['eaos.v1', 'eaos.key.secret-key-123']);
    expect(s.url).not.toContain('secret');
    sessionStorage.clear();
  });

  it('stops and signals sign-in when the server rejects the key (4401)', () => {
    const onUnauthorized = vi.fn();
    window.addEventListener('eaos:unauthorized', onUnauthorized);
    const { result } = renderHook(() => useEventStream('r1', 0));
    act(() => FakeSocket.all[0].drop(4401));
    act(() => { vi.advanceTimersByTime(5000); });
    expect(result.current.status).toBe('unauthorized');
    expect(FakeSocket.all).toHaveLength(1);
    expect(onUnauthorized).toHaveBeenCalledOnce();
    window.removeEventListener('eaos:unauthorized', onUnauthorized);
  });

  it('collects events, and resumes after the last seq when the connection drops', () => {
    const onEvent = vi.fn();
    const { result } = renderHook(() => useEventStream('r1', 0, { onEvent }));
    const first = FakeSocket.all[0];
    expect(first.url).toMatch(/\/api\/v1\/runs\/r1\/stream\?after_seq=0$/);
    act(() => { first.open(); first.send(ev(5)); first.send(ev(6)); });
    expect(result.current.status).toBe('live');
    expect(result.current.events.map((e) => e.seq)).toEqual([5, 6]);
    expect(onEvent).toHaveBeenCalledTimes(2);

    act(() => first.drop());
    expect(result.current.status).toBe('reconnecting');
    act(() => { vi.advanceTimersByTime(1000); });
    expect(FakeSocket.all[1].url).toMatch(/after_seq=6$/); // nothing missed, nothing repeated
  });

  it('keeps a late-committed event in seq order and never duplicates it', () => {
    const { result } = renderHook(() => useEventStream('r1', 0));
    const s = FakeSocket.all[0];
    act(() => { s.open(); s.send(ev(5)); s.send(ev(7)); s.send(ev(6)); s.send(ev(6)); });
    expect(result.current.events.map((e) => e.seq)).toEqual([5, 6, 7]);
    act(() => s.drop());
    act(() => { vi.advanceTimersByTime(1000); });
    expect(FakeSocket.all[1].url).toMatch(/after_seq=7$/);  // resumes after the highest, not the last received
  });

  it('stops on the end message and does not reconnect', () => {
    const { result } = renderHook(() => useEventStream('r1', 0));
    const s = FakeSocket.all[0];
    act(() => { s.open(); s.send({ type: 'end', state: 'SUCCEEDED', last_seq: 9 }); s.drop(1000); });
    expect(result.current).toMatchObject({ status: 'ended', endState: 'SUCCEEDED' });
    act(() => { vi.advanceTimersByTime(5000); });
    expect(FakeSocket.all).toHaveLength(1);
  });

  it('gives up on an unknown run (close code 4404)', () => {
    const { result } = renderHook(() => useEventStream('nope', 0));
    act(() => FakeSocket.all[0].drop(4404));
    act(() => { vi.advanceTimersByTime(5000); });
    expect(result.current.status).toBe('ended');
    expect(FakeSocket.all).toHaveLength(1);
  });

  it('does not connect until a starting point is known, and uses the all-runs stream for null', () => {
    const { rerender } = renderHook(({ start }) => useEventStream(null, start), { initialProps: { start: null as number | null } });
    expect(FakeSocket.all).toHaveLength(0);
    rerender({ start: 42 });
    expect(FakeSocket.all[0].url).toMatch(/\/api\/v1\/events\/stream\?after_seq=42$/);
  });
});
