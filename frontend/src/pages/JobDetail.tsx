import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, errorMessage } from '../api/client'
import type { Job, User } from '../api/types'

export default function JobDetail({ user }: { user: User }) {
  const { jobId = '' } = useParams()
  const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(jobId)
  const job = useQuery({ queryKey: ['jobs', user.id, 'detail', jobId], queryFn: ({ signal }) => api<Job>(`/api/v1/jobs/${jobId}`, { signal }), enabled: valid, refetchInterval: q => q.state.data && !['queued', 'running'].includes(q.state.data.status) ? false : 3000 })
  const running = job.data?.status === 'running'
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const interval = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(interval)
  }, [running])
  if (!valid) return <section className="panel"><p role="alert">Invalid job ID.</p><Link to="/jobs" className="text-link">Back to jobs</Link></section>
  if (job.isPending) return <p role="status">Loading job…</p>
  if (job.isError) return <section className="panel"><p role="alert" className="error">{errorMessage(job.error)}</p><button className="secondary" onClick={() => void job.refetch()}>Retry</button><Link to="/jobs" className="text-link">Back to jobs</Link></section>
  const data = job.data
  const progress = data.status === 'running' ? data.progress : null
  const diagnostics = data.discovery_type === 'website_directory' ? data.directory_diagnostics : null
  const seconds = data.duration_seconds ?? (running && data.started_at ? Math.max(0, (now - Date.parse(data.started_at)) / 1000) : null)
  const duration = seconds === null ? '—' : `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
  return <>
    <header className="page-heading"><Link className="text-link" to="/jobs">← Job history</Link><h1>{data.discovery_type === 'website_directory' ? (data.directory_url ?? 'Website directory') : data.query}</h1><p className="muted">{data.discovery_type === 'website_directory' ? 'Website directory' : data.city ? `${data.city}, ${data.country_code}` : `Country-wide · ${data.country_code}`} · Requested {data.max_results} results</p></header>
    <section className="panel"><div className="panel-heading"><h2>Extraction status</h2><span className={`status status-${data.status}`}>{data.status}</span></div>
      {data.status === 'queued' && <p className="notice" role="status">Waiting for the background worker. You can leave this page.</p>}
      {data.status === 'running' && <p className="notice" role="status">Discovery and contact extraction are in progress. Results are recorded when the job finishes.</p>}
      {data.status === 'partial' && <p className="notice">{data.result_count >= data.max_results ? 'Requested number of businesses saved. Some contact extraction or processing issues remain.' : 'Some results were saved, but extraction did not finish fully.'}</p>}
      {data.status === 'failed' && <p role="alert" className="error">{diagnostics?.failure_message ?? 'The job failed. Review the job with your administrator before re-fetching.'}</p>}
      {data.status === 'cancelled' && <p className="muted">This job was cancelled.</p>}
      {diagnostics && ['completed', 'partial'].includes(data.status) && <section className="notice" aria-label="Directory diagnostics">
        <strong>Directory extraction summary</strong>
        <p>Saved {data.result_count} of up to {data.max_results} requested businesses. The requested limit is a maximum, not the directory's total membership.</p>
        <dl className="detail-list">
          {diagnostics.total_discovered != null && <><dt>Discovered candidates</dt><dd>{diagnostics.total_discovered}</dd></>}
          {diagnostics.total_processed != null && <><dt>Processed candidates</dt><dd>{diagnostics.total_processed}</dd></>}
          {diagnostics.businesses_with_email != null && <><dt>Processed with email</dt><dd>{diagnostics.businesses_with_email}</dd></>}
          {diagnostics.businesses_with_phone != null && <><dt>Processed with phone</dt><dd>{diagnostics.businesses_with_phone}</dd></>}
          {diagnostics.businesses_with_website != null && <><dt>Processed with website</dt><dd>{diagnostics.businesses_with_website}</dd></>}
          {diagnostics.businesses_with_address != null && <><dt>Processed with address</dt><dd>{diagnostics.businesses_with_address}</dd></>}
          {diagnostics.incomplete_contacts != null && <><dt>Incomplete contact extraction</dt><dd>{diagnostics.incomplete_contacts}</dd></>}
          {diagnostics.no_contacts != null && <><dt>No contacts found</dt><dd>{diagnostics.no_contacts}</dd></>}
          {diagnostics.no_website != null && <><dt>No eligible website</dt><dd>{diagnostics.no_website}</dd></>}
          {diagnostics.warning_count != null && <><dt>Directory warnings</dt><dd>{diagnostics.warning_count}</dd></>}
          {diagnostics.ambiguous_matches != null && <><dt>Ambiguous identities</dt><dd>{diagnostics.ambiguous_matches}</dd></>}
          {diagnostics.listing_pages_fetched != null && <><dt>Listing pages fetched</dt><dd>{diagnostics.listing_pages_fetched}</dd></>}
          {diagnostics.profiles_attempted != null && <><dt>Profiles attempted</dt><dd>{diagnostics.profiles_attempted}</dd></>}
          {diagnostics.profiles_unmatched != null && <><dt>Profiles lacking identity evidence</dt><dd>{diagnostics.profiles_unmatched}</dd></>}
          {diagnostics.profiles_unavailable != null && <><dt>Unavailable profiles</dt><dd>{diagnostics.profiles_unavailable}</dd></>}
          {diagnostics.profiles_not_attempted != null && <><dt>Profiles not attempted</dt><dd>{diagnostics.profiles_not_attempted}</dd></>}
          {diagnostics.retry_requests != null && <><dt>Directory retries</dt><dd>{diagnostics.retry_requests}</dd></>}
        </dl>
        {data.status === 'partial' && <p>Saved leads remain exportable. Review their contact details before use.</p>}
      </section>}
      {progress && <section aria-label="Live extraction progress" className="notice">
        <strong>{progress.stage === 'searching' ? 'Discovering businesses' : progress.stage === 'saving' ? 'Saving results' : 'Extracting contacts'}</strong>
        {progress.stage === 'saving' && <p>Contact processing is complete. Results are being saved in one transaction.</p>}
        {progress.total !== null && <><p>{progress.processed} of {progress.total} discovered businesses processed</p><progress aria-label="Businesses processed" value={progress.processed} max={Math.max(1, progress.total)} /></>}
        <div className="metrics">
          <article className="metric"><span>Website issues</span><strong>{progress.website_failures}</strong></article>
          <article className="metric"><span>Processing failures</span><strong>{progress.processing_failures}</strong></article>
          <article className="metric"><span>Email entries</span><strong>{progress.email_count}</strong></article>
          <article className="metric"><span>Phone entries</span><strong>{progress.phone_count}</strong></article>
        </div><small>Last progress update: {new Date(progress.updated_at).toLocaleTimeString()}</small>
      </section>}
      <div className="metrics"><article className="metric"><span>Saved results</span><strong>{data.result_count}</strong></article><article className="metric"><span>Processing failures</span><strong>{data.failure_count}</strong></article><article className="metric"><span>Duration</span><strong>{duration}</strong></article>{user.role === 'admin' && <article className="metric"><span>Reported credits</span><strong>{data.reported_credits ?? '—'}</strong><span>Unknown responses: {data.unknown_credit_responses ?? '—'}</span></article>}</div>
      <dl className="detail-list"><dt>Job ID</dt><dd>{data.id}</dd><dt>Created</dt><dd>{new Date(data.created_at).toLocaleString()}</dd><dt>Started</dt><dd>{data.started_at ? new Date(data.started_at).toLocaleString() : '—'}</dd><dt>Finished</dt><dd>{data.completed_at ? new Date(data.completed_at).toLocaleString() : '—'}</dd></dl>
      <div className="actions"><button className="secondary" disabled={job.isFetching} onClick={() => void job.refetch()}>Refresh</button>{['completed', 'partial'].includes(data.status) && <Link className="primary" to="/exports">Export stored leads</Link>}</div>
    </section>
  </>
}
