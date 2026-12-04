import { Fragment } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Sparkles } from 'lucide-react';
import { api } from '../lib/api';
import type { PageTopic } from '../lib/readable';
import { AiLabel } from './Readable';
import { Button, ErrorBox } from './ui';

/** "Explain in plain language" for any page (D-35): sends the page's own figures to the local model and shows its
 *  explanation, labelled AI-written, with any number it could not back up. Nothing is stored. */
export function ExplainPage({ topic, facts, what = 'this page' }: { topic: PageTopic; facts: unknown; what?: string }) {
  const explain = useMutation({ mutationFn: () => api.explainPage(topic, facts) });
  const e = explain.data;
  return (
    <section className="mb-5 rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        <div className="flex items-center gap-2 text-sm text-fg-2">
          {e ? <><span className="font-medium text-fg">In plain language</span><AiLabel /></> : <>Not sure what {what} shows?</>}
        </div>
        <Button variant={e ? 'secondary' : 'primary'} disabled={facts == null || explain.isPending} onClick={() => explain.mutate()}>
          <Sparkles className="h-4 w-4" />
          {explain.isPending ? 'Writing the explanation (about 5-30 s)…' : e ? 'Explain again' : `Explain ${what} in plain language`}
        </Button>
      </div>
      {(explain.error || e) && (
        <div className="space-y-3 border-t border-line px-4 py-3 text-sm">
          <ErrorBox error={explain.error} />
          {e && (<>
            <p className="text-base font-medium text-fg">{e.explanation.headline}</p>
            <ul className="list-disc space-y-1 pl-5 text-fg-2">{e.explanation.points.map((p, i) => <li key={i}>{p}</li>)}</ul>
            {e.explanation.terms.length > 0 && (
              <div>
                <div className="mb-1 text-xs uppercase tracking-wider text-muted">Words on this page</div>
                <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
                  {e.explanation.terms.map((t, i) => (<Fragment key={i}><dt className="font-mono text-xs text-fg">{t.term}</dt>
                    <dd className="text-fg-2">{t.meaning}</dd></Fragment>))}
                </dl>
              </div>
            )}
            <div className="space-y-1 text-xs text-muted">
              <p>{e.disclaimer} Model: <span className="font-mono">{e.model}</span>, {Math.round(e.latency_ms / 1000)} s.</p>
              {e.unverified_numbers.length > 0 && (
                <p className="text-warn">Numbers in this text not found on the page (do not rely on them): {e.unverified_numbers.join(', ')}</p>
              )}
            </div>
          </>)}
        </div>
      )}
    </section>
  );
}
