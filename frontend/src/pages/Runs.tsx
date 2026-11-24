import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { dateTime, duration, shortId } from '../lib/format';
import { Card, Empty, ErrorBox, Loading, PageHeader, StateBadge, Table, td } from '../components/ui';

export default function Runs() {
  const runs = useQuery({ queryKey: ['runs', 100], queryFn: () => api.runs(100), refetchInterval: 5_000 });
  return (
    <>
      <PageHeader title="Execution Monitor" subtitle="Runs, newest first. Open one to follow it live." />
      <Card>
        <ErrorBox error={runs.error} />
        {runs.isLoading && <Loading />}
        {runs.data?.length === 0 && <Empty>No runs yet. <Link to="/workflows/new" className="text-accent">Start one</Link>.</Empty>}
        {!!runs.data?.length && (
          <Table head={['Run', 'Objective', 'State', 'Planner', 'Created', 'Duration']}>
            {runs.data.map((r) => (
              <tr key={r.id} className="hover:bg-elevated">
                <td className={td}><Link to={`/runs/${r.id}`} className="font-mono text-accent">{shortId(r.id)}</Link></td>
                <td className={td + ' max-w-md truncate text-fg-2'} title={r.objective}>{r.objective}</td>
                <td className={td}><StateBadge state={r.state} /></td>
                <td className={td + ' text-fg-2'}>{r.planner}</td>
                <td className={td + ' text-fg-2'}>{dateTime(r.created_at)}</td>
                <td className={td + ' font-mono text-fg-2'}>{duration(r.started_at, r.finished_at)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
