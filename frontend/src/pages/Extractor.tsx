import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, errorMessage } from '../api/client'
import type { Country, Job, SearchCheck, SearchInput, User } from '../api/types'
import { sessionKey } from '../auth/session'

export default function Extractor({ user }: { user: User }) {
  const [country, setCountry] = useState('')
  const [city, setCity] = useState('')
  const [query, setQuery] = useState('')
  const [maximum, setMaximum] = useState('10')
  const [pending, setPending] = useState<{ input: SearchInput; check: SearchCheck } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  const operation = useRef<AbortController | null>(null)
  useEffect(() => () => operation.current?.abort(), [])
  const navigate = useNavigate()
  const client = useQueryClient()
  const countries = useQuery({ queryKey: ['countries', user.id], queryFn: ({ signal }) => api<Country[]>('/api/v1/countries', { signal }) })

  async function submit(input: SearchInput, refetch: boolean, signal: AbortSignal) {
    const job = await api<Job>('/api/v1/jobs', { method: 'POST', body: { ...input, refetch }, signal })
    await client.invalidateQueries({ queryKey: ['jobs', user.id] })
    if (!signal.aborted) navigate(`/jobs/${job.id}`)
  }
  function report(e: unknown) {
    setError(e instanceof ApiError && e.status === 409 ? 'Another submission changed this search. Check again before submitting.' : errorMessage(e))
    if (e instanceof ApiError && (e.status === 401 || e.code === 'password_change_required')) void client.invalidateQueries({ queryKey: sessionKey })
  }
  async function check(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (lock.current) return
    const input = { country_code: country, city: city.trim(), query: query.trim(), max_results: Number(maximum) }
    if (!countries.data?.some(c => c.code === country) || !input.city || !input.query || !Number.isInteger(input.max_results) || input.max_results < 1 || input.max_results > 100) {
      setError('Select a country, enter a city and search, and choose 1–100 results.'); return
    }
    lock.current = true; setBusy(true); setError(''); setPending(null)
    const controller = new AbortController(); operation.current = controller
    try {
      const result = await api<SearchCheck>('/api/v1/searches/check', { method: 'POST', body: input, signal: controller.signal })
      if (controller.signal.aborted) return
      if (result.exists || result.active_job) setPending({ input, check: result })
      else await submit(input, false, controller.signal)
    } catch (e) { if (!controller.signal.aborted) report(e) } finally { operation.current = null; lock.current = false; if (!controller.signal.aborted) setBusy(false) }
  }
  async function confirmRefetch() {
    if (!pending?.check.refetch_allowed || pending.check.active_job || lock.current) return
    lock.current = true; setBusy(true); setError('')
    const controller = new AbortController(); operation.current = controller
    try { await submit(pending.input, true, controller.signal) } catch (e) { if (!controller.signal.aborted) report(e) } finally { operation.current = null; lock.current = false; if (!controller.signal.aborted) { setPending(null); setBusy(false) } }
  }
  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Extractor</p><h1>Extract business leads</h1><p className="muted">Create a background search. Results are stored in the shared database for export.</p></header>
    <section className="panel feature-form">
      <h2>Search configuration</h2>
      {countries.isError && <div role="alert" className="error">{errorMessage(countries.error)} <button className="secondary" onClick={() => void countries.refetch()}>Retry</button></div>}
      <form className="form-stack" onSubmit={e => void check(e)}>
        <fieldset disabled={busy || pending !== null || countries.isPending || countries.isError} className="form-stack">
          <label>Country<select required value={country} onChange={e => setCountry(e.target.value)}><option value="">{countries.isPending ? 'Loading countries…' : 'Select a country'}</option>{countries.data?.map(c => <option key={c.code} value={c.code}>{c.name} ({c.code})</option>)}</select></label>
          <label>City<input required maxLength={100} value={city} onChange={e => setCity(e.target.value)} placeholder="Kathmandu" /></label>
          <label>Business search<input required maxLength={250} value={query} onChange={e => setQuery(e.target.value)} placeholder="Travel agencies" /></label>
          <label>Maximum results<input required type="number" min={1} max={100} step={1} value={maximum} onChange={e => setMaximum(e.target.value)} /></label>
          <p className="small muted">Paid requests are subject to worker limits. The actual number of businesses may be lower than requested.</p>
          <button className="primary" type="submit">{busy ? 'Checking search…' : 'Check and queue extraction'}</button>
        </fieldset>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {pending && <section className="notice" aria-labelledby="duplicate-title">
        <h2 id="duplicate-title">{pending.check.active_job ? 'Search already running or queued' : 'Previous search found'}</h2>
        <p>{pending.input.query} · {pending.input.city}, {pending.input.country_code}</p>
        <p>{pending.check.active_job ? 'An active job already exists. A second job cannot be queued.' : 'Existing leads remain available in exports. Re-fetching uses additional Serper requests.'}</p>
        {pending.check.latest_job && <Link className="text-link" to={`/jobs/${pending.check.latest_job.id}`}>View existing job</Link>}
        <div className="actions"><button className="secondary" disabled={busy} onClick={() => setPending(null)}>Back</button>{pending.check.refetch_allowed && !pending.check.active_job && <button className="primary" disabled={busy} onClick={() => void confirmRefetch()}>{busy ? 'Submitting…' : 'Confirm paid re-fetch'}</button>}</div>
      </section>}
    </section>
  </>
}
