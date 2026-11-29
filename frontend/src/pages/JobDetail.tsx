import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, errorMessage } from '../api/client'
import type { Job, User } from '../api/types'

export default function JobDetail({ user }: { user: User }) {
  const { jobId = '' } = useParams()
  const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(jobId)
  const job = useQuery({ queryKey: ['jobs', user.id, 'detail', jobId], queryFn: ({ signal }) => api<Job>(`/api/v1/jobs/${jobId}`, { signal }), enabled: valid, refetchInterval: q => q.state.data && !['queued', 'running'].includes(q.state.data.status) ? false : 3000 })
  if (!valid) return <section className="panel"><p role="alert">Invalid job ID.</p><Link to="/jobs" className="text-link">Back to jobs</Link></section>
  if (job.isPending) return <p role="status">Loading job…</p>
  if (job.isError) return <section className="panel"><p role="alert" className="error">{errorMessage(job.error)}</p><button className="secondary" onClick={() => void job.refetch()}>Retry</button><Link to="/jobs" className="text-link">Back to jobs</Link></section>
  const data = job.data
  return <>
    <header className="page-heading"><Link className="text-link" to="/jobs">← Job history</Link><h1>{data.query}</h1><p className="muted">{data.city}, {data.country_code} · Requested {data.max_results} results</p></header>
    <section className="panel"><div className="panel-heading"><h2>Extraction status</h2><span className={`status status-${data.status}`}>{data.status}</span></div>
      {data.status === 'queued' && <p className="notice" role="status">Waiting for the background worker. You can leave this page.</p>}
      {data.status === 'running' && <p className="notice" role="status">Discovery and contact extraction are in progress. Results are recorded when the job finishes.</p>}
      {data.status === 'partial' && <p className="notice">Some results were saved, but extraction did not finish fully.</p>}
      {data.status === 'failed' && <p role="alert" className="error">The job failed. Review the job with your administrator before re-fetching.</p>}
      {data.status === 'cancelled' && <p className="muted">This job was cancelled.</p>}
      <div className="metrics"><article className="metric"><span>Saved results</span><strong>{data.result_count}</strong></article><article className="metric"><span>Failures</span><strong>{data.failure_count}</strong></article><article className="metric"><span>Duration</span><strong>{data.duration_seconds === null ? '—' : `${data.duration_seconds.toFixed(1)}s`}</strong></article>{user.role === 'admin' && <article className="metric"><span>Reported credits</span><strong>{data.reported_credits ?? '—'}</strong><span>Unknown responses: {data.unknown_credit_responses ?? '—'}</span></article>}</div>
      <dl className="detail-list"><dt>Job ID</dt><dd>{data.id}</dd><dt>Created</dt><dd>{new Date(data.created_at).toLocaleString()}</dd><dt>Started</dt><dd>{data.started_at ? new Date(data.started_at).toLocaleString() : '—'}</dd><dt>Finished</dt><dd>{data.completed_at ? new Date(data.completed_at).toLocaleString() : '—'}</dd></dl>
      <div className="actions"><button className="secondary" disabled={job.isFetching} onClick={() => void job.refetch()}>Refresh</button>{['completed', 'partial'].includes(data.status) && <Link className="primary" to="/exports">Export stored leads</Link>}</div>
    </section>
  </>
}
