// WebSocket subscription to /api/v1/.../stream with resume-by-seq on reconnect.
import { useEffect, useRef, useState } from 'react';
import { wsUrl } from './api';
import type { RunEvent } from './types';

export type StreamStatus = 'connecting' | 'live' | 'ended' | 'reconnecting';

interface Options {
  /** Called for every event as it arrives (e.g. to refresh queries). */
  onEvent?: (e: RunEvent) => void;
  /** Keep at most this many events in memory (oldest dropped). */
  keep?: number;
}

/** Stream one run (`/runs/{id}/stream`) or, with runId === null, every run (`/events/stream`).
 *  `startAfter === null` means "not yet": nothing connects until a sequence number is known. */
export function useEventStream(runId: string | null, startAfter: number | null = 0, opts: Options = {}) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [status, setStatus] = useState<StreamStatus>('connecting');
  const [endState, setEndState] = useState<string | null>(null);
  const onEvent = useRef(opts.onEvent);
  onEvent.current = opts.onEvent;
  const keep = opts.keep ?? 5000;

  useEffect(() => {
    if (startAfter === null) return;
    let lastSeq = startAfter;
    let ws: WebSocket | null = null;
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    setEvents([]);
    setEndState(null);
    setStatus('connecting');

    const connect = () => {
      const path = runId ? `/runs/${runId}/stream` : '/events/stream';
      ws = new WebSocket(wsUrl(`${path}?after_seq=${lastSeq}`));
      ws.onopen = () => setStatus('live');
      ws.onmessage = (msg) => {
        const m = JSON.parse(msg.data);
        if (m.type === 'event') {
          lastSeq = m.seq;
          setEvents((prev) => {
            const next = prev.length >= keep ? prev.slice(prev.length - keep + 1) : prev.slice();
            next.push(m as RunEvent);
            return next;
          });
          onEvent.current?.(m as RunEvent);
        } else if (m.type === 'end') {
          stopped = true;
          setEndState(m.state);
          setStatus('ended');
        }
      };
      ws.onclose = (ev) => {
        if (stopped || ev.code === 4404) {
          if (ev.code === 4404) setStatus('ended');
          return;
        }
        setStatus('reconnecting');
        retry = setTimeout(connect, 1000); // resumes after lastSeq: nothing is missed
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      ws?.close();
    };
  }, [runId, startAfter, keep]);

  return { events, status, endState };
}
