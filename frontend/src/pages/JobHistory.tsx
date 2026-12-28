import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, errorMessage } from '../api/client'
import type { JobPage, JobStatus, User } from '../api/types'

const statuses: JobStatus[] = ['queued', 'running', 'completed', 'partial', 'failed', 'cancelled']
const pageSize = 20

export default function JobHistory({ user }: { user: User }) {
  const [status, setStatus] = useState('')
  const [method, setMethod] = useState('')
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ limit: String(pageSize), offset: String(offset) })
  if (status) params.set('status', status)
  if (method) params.set('discovery_type', method)
  const jobs = useQuery({ queryKey: ['jobs', user.id, status, method, offset], queryFn: ({ signal }) => api<JobPage>(`/api/v1/jobs?${params}`, { signal }), refetchInterval: 10_000 })
  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Jobs</p><h1>Job history</h1><p className="muted">Track submitted searches and their outcomes. Status refreshes every 10 seconds.</p></header>
    <section className="panel">
      <div className="panel-heading"><label>Status<select value={status} onChange={e => { setStatus(e.target.value); setOffset(0) }}><option value="">All statuses</option>{statuses.map(s => <option key={s} value={s}>{s}</option>)}</select></label><label>Method<select value={method} onChange={e => { setMethod(e.target.value); setOffset(0) }}><option value="">All methods</option><option value="business_search">Business Search</option><option value="website_directory">Website Directory</option></select></label><div className="actions"><button className="secondary" disabled={jobs.isFetching} onClick={() => void jobs.refetch()}>Refresh</button><Link to="/extract" className="primary">New search</Link></div></div>
      {jobs.isPending ? <p role="status">Loading jobs…</p> : jobs.isError ? <p role="alert" className="error">{errorMessage(jobs.error)}</p> : <>
        {jobs.data.items.length === 0 ? <p className="muted">No jobs on this page.</p> : <div className="table-scroll"><table className="job-history-table"><thead><tr><th>Search</th><th>Location</th><th>Status</th><th>Results</th><th>Failures</th><th>Created</th>{user.role === 'admin' && <th>Credits</th>}</tr></thead><tbody>{jobs.data.items.map(job => <tr key={job.id}><td><Link className="text-link" to={`/jobs/${job.id}`}>{job.discovery_type === 'website_directory' ? (job.directory_url ?? 'Website directory') : job.query}</Link></td><td>{job.discovery_type === 'website_directory' ? 'Website directory' : job.city ? `${job.city}, ${job.country_code}` : `Country-wide · ${job.country_code}`}</td><td><span className={`status status-${job.status}`}>{job.status}</span></td><td>{job.result_count}</td><td>{job.failure_count}</td><td>{new Date(job.created_at).toLocaleString()}</td>{user.role === 'admin' && <td>{job.reported_credits ?? '—'}</td>}</tr>)}</tbody></table></div>}
        <div className="actions"><button className="secondary" disabled={offset === 0} onClick={() => setOffset(v => Math.max(0, v - pageSize))}>Previous</button><span className="small muted">Page {Math.floor(offset / pageSize) + 1}</span><button className="secondary" disabled={!jobs.data.has_more || offset + pageSize > 100000} onClick={() => setOffset(v => v + pageSize)}>Next</button></div>
      </>}
    </section>
  </>
}
