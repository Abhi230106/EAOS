import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import type { RunEvent } from '../lib/types';
import { shortId, time } from '../lib/format';
import { cx } from './ui';

function tone(t: string) {
  if (t.endsWith('SUCCEEDED')) return 'text-ok';
  if (t.endsWith('FAILED') || t.endsWith('TIMED_OUT')) return 'text-err';
  if (t.endsWith('RETRYING') || t.endsWith('BLOCKED')) return 'text-warn';
  if (t.startsWith('RUN_')) return 'text-accent';
  return 'text-fg-2';
}

export function EventLog({ events, showRun = false, height = 'h-80', follow = true }: {
  events: RunEvent[]; showRun?: boolean; height?: string; follow?: boolean;
}) {
  // Follow the newest event by scrolling this box only (scrollIntoView would also scroll the page).
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [events.length, follow]);
  return (
    <div ref={box} className={cx('overflow-y-auto rounded-md border border-line bg-bg font-mono text-xs', height)}>
      {events.length === 0 && <div className="p-3 text-muted">No events yet.</div>}
      {events.map((e) => (
        <div key={e.seq} className="flex gap-3 border-b border-line/50 px-3 py-1.5">
          <span className="w-14 shrink-0 text-muted">#{e.seq}</span>
          <span className="w-20 shrink-0 text-muted">{time(e.created_at)}</span>
          {showRun && (
            <Link to={`/runs/${e.run_id}`} className="w-20 shrink-0 text-accent-dim hover:text-accent">{shortId(e.run_id)}</Link>
          )}
          <span className={cx('w-36 shrink-0', tone(e.event_type))}>{e.event_type}</span>
          <span className="min-w-0 break-words text-fg-2">{e.message}</span>
        </div>
      ))}
    </div>
  );
}
