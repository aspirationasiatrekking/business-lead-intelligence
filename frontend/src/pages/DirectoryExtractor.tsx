import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, errorMessage } from '../api/client'
import type { Job, SearchCheck, User } from '../api/types'
import { sessionKey } from '../auth/session'

const CATO = 'https://www.cato.travel/our-members'
type Input = { directory_url: string; max_results: number }

export default function DirectoryExtractor({ user }: { user: User }) {
  const [url, setUrl] = useState('')
  const [limit, setLimit] = useState(100)
  const [pending, setPending] = useState<{ input: Input; check: SearchCheck } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef<AbortController | null>(null)
  useEffect(() => () => operation.current?.abort(), [])
  const client = useQueryClient()
  const navigate = useNavigate()
  const capability = useQuery({ queryKey: ['directory-capability', user.id], queryFn: ({ signal }) => api<{ enabled: boolean; generic?: boolean }>('/api/v1/directories/capability', { signal }) })

  const directories = useQuery({ queryKey: ['directories', user.id], queryFn: ({ signal }) => api<{ directory_url: string; business_count: number }[]>('/api/v1/directories', { signal }), enabled: capability.data?.enabled === true })

  async function execute(input: Input, refetch: boolean) {
    if (operation.current || !capability.data?.enabled) return
    const controller = new AbortController(); operation.current = controller
    setBusy(true); setError('')
    try {
      if (!refetch) {
        const check = await api<SearchCheck>('/api/v1/directories/check', { method: 'POST', body: input, signal: controller.signal })
        if (controller.signal.aborted) return
        if (check.exists || check.active_job) { setPending({ input, check }); return }
      }
      const job = await api<Job>('/api/v1/directories/jobs', { method: 'POST', body: { ...input, refetch }, signal: controller.signal })
      await client.invalidateQueries({ queryKey: ['jobs', user.id] })
      if (!controller.signal.aborted) navigate(`/jobs/${job.id}`)
    } catch (e) {
      if (!controller.signal.aborted) {
        setPending(null); setError(errorMessage(e))
        if (e instanceof ApiError && (e.status === 401 || e.code === 'password_change_required')) void client.invalidateQueries({ queryKey: sessionKey })
      }
    } finally { operation.current = null; if (!controller.signal.aborted) setBusy(false) }
  }
  function check(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const normalized = url.trim()
    if (!normalized.startsWith('https://') || !Number.isInteger(limit) || limit < 1 || limit > 100) { setError('Enter an HTTPS directory and a limit from 1 to 100.'); return }
    if (!capability.data?.generic && directories.data && !directories.data.some(row => row.directory_url === normalized || (row.directory_url === CATO && normalized === `${CATO}/`))) { setError('This directory requires operator review before extraction.'); return }
    void execute({ directory_url: normalized, max_results: limit }, false)
  }
  return <>
    <header className="page-heading"><h1>Website directory extraction</h1><p className="muted">Extract contact information from official member websites. No Serper requests.</p></header>
    <section className="panel feature-form">
      {capability.isPending && <p role="status">Checking availability…</p>}
      {capability.isError && <p role="alert" className="error">{errorMessage(capability.error)} <button className="secondary" onClick={() => void capability.refetch()}>Retry</button></p>}
      {capability.data && !capability.data.enabled && <p className="notice">Directory extraction is disabled until the administrator enables it.</p>}
      <form className="form-stack" onSubmit={check}>
        <fieldset className="form-stack" disabled={busy || pending !== null || !capability.data?.enabled}>
          <label>Directory URL<input type="url" placeholder="Enter a public directory URL" list="approved-directories" maxLength={2048} required value={url} onChange={e => setUrl(e.target.value)} /></label>
          <datalist id="approved-directories">{directories.data?.map(row => <option key={row.directory_url} value={row.directory_url} />)}</datalist>
          <p className="small muted">{capability.data?.generic ? 'Public HTTPS static directories: candidate links are heuristic and require review. Some websites are unsupported.' : 'Only operator-reviewed directories are supported. New websites must be approved before extraction.'}</p>
          <label>Maximum directory results<input type="number" min={1} max={100} required value={limit} onChange={e => setLimit(Number(e.target.value))} /></label>
          <button className="primary" type="submit">{busy ? 'Checking directory…' : 'Check and queue directory extraction'}</button>
        </fieldset>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {pending && <section className="notice"><h2>{pending.check.active_job ? 'Directory already running or queued' : 'Previous directory found'}</h2>
        {pending.check.latest_job && <Link to={`/jobs/${pending.check.latest_job.id}`}>View existing job</Link>}
        <div className="actions"><button className="secondary" disabled={busy} onClick={() => setPending(null)}>Back</button>{pending.check.refetch_allowed && !pending.check.active_job && <button className="primary" disabled={busy} onClick={() => void execute(pending.input, true)}>Confirm directory re-fetch</button>}</div>
      </section>}
    </section>
  </>
}
