import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, errorMessage } from '../api/client'
import type { JobPage, User } from '../api/types'

export default function Dashboard({ user }: { user: User }) {
  const jobs = useQuery({
    queryKey: ['jobs', user.id, 'recent'],
    queryFn: ({ signal }) => api<JobPage>('/api/v1/jobs?limit=10', { signal }),
    refetchInterval: 10_000,
  })
  const rows = jobs.data?.items ?? []
  const active = rows.filter(j => j.status === 'queued' || j.status === 'running').length
  const completed = rows.filter(j => j.status === 'completed').length
  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Overview</p><h1>Dashboard</h1><p className="muted">Signed in as {user.display_name}. Review the latest extraction activity.</p><div className="actions"><Link className="primary" to="/extract">New extraction</Link><Link className="secondary" to="/exports">Export leads</Link></div></header>
    {jobs.isPending ? <p role="status">Loading jobs…</p> : jobs.isError ? <div className="panel"><p role="alert" className="error">{errorMessage(jobs.error)}</p><button className="secondary" onClick={() => void jobs.refetch()}>Retry</button></div> : <>
      <p className="small muted">Summary of the {rows.length} most recent jobs, not database-wide totals.</p>
      <div className="metrics">
        <article className="metric"><span>Recent jobs</span><strong>{rows.length}</strong></article>
        <article className="metric"><span>Active in recent jobs</span><strong>{active}</strong></article>
        <article className="metric"><span>Completed in recent jobs</span><strong>{completed}</strong></article>
        {user.role === 'admin' && <article className="metric"><span>Reported credits in recent jobs</span><strong>{rows.some(j => j.reported_credits === null) ? '—' : rows.reduce((sum, j) => sum + (j.reported_credits ?? 0), 0)}</strong></article>}
      </div>
      <section className="panel"><div className="panel-heading"><h2>Recent extraction jobs</h2><button className="secondary" disabled={jobs.isFetching} onClick={() => void jobs.refetch()}>Refresh</button></div>
        {rows.length === 0 ? <p className="muted">No extraction jobs yet.</p> : <div className="table-scroll"><table><thead><tr><th>Search</th><th>Location</th><th>Status</th><th>Results</th><th>Created</th></tr></thead><tbody>{rows.map(job => <tr key={job.id}><td>{job.discovery_type === 'website_directory' ? (job.directory_url ?? 'Website directory') : job.query}</td><td>{job.discovery_type === 'website_directory' ? 'Website directory' : `${job.city}, ${job.country_code}`}</td><td><span className={`status status-${job.status}`}>{job.status}</span></td><td>{job.result_count}</td><td>{new Date(job.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
        {jobs.data.has_more && <p className="small muted">More jobs are available in the history page.</p>}
      <Link to="/jobs" className="text-link">View all jobs</Link></section>
    </>}
  </>
}
