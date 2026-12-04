// WebSocket subscription to /api/v1/.../stream with resume-by-seq on reconnect.
import { useEffect, useRef, useState } from 'react';
import { wsUrl } from './api';
import { getApiKey, signalUnauthorized } from './auth';
import type { RunEvent } from './types';

export type StreamStatus = 'connecting' | 'live' | 'ended' | 'reconnecting' | 'unauthorized';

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
      // the key travels in the handshake's subprotocol list, never in the URL (D-28)
      const key = getApiKey();
      const protocols = key ? ['eaos.v1', `eaos.key.${key}`] : ['eaos.v1'];
      ws = new WebSocket(wsUrl(`${path}?after_seq=${lastSeq}`), protocols);
      ws.onopen = () => setStatus('live');
      ws.onmessage = (msg) => {
        const m = JSON.parse(msg.data);
        if (m.type === 'event') {
          lastSeq = Math.max(lastSeq, m.seq);  // an event that committed late can arrive out of order
          setEvents((prev) => {
            if (prev.some((e) => e.seq === m.seq)) return prev;  // never twice
            const next = prev.length >= keep ? prev.slice(prev.length - keep + 1) : prev.slice();
            let i = next.length;
            while (i > 0 && next[i - 1].seq > m.seq) i--;  // keep the log in seq order
            next.splice(i, 0, m as RunEvent);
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
        if (ev.code === 4401) {
          stopped = true;
          setStatus('unauthorized');
          signalUnauthorized();
          return;
        }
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
