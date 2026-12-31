import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, errorMessage } from '../api/client'
import type { Country, Job, SearchCheck, SearchInput, User } from '../api/types'
import { sessionKey } from '../auth/session'
import SearchableSelect from '../components/SearchableSelect'
import './Extractor.css'
import DirectoryExtractor from './DirectoryExtractor'
import CountryBatchExtractor from './CountryBatchExtractor'
import CityBatchExtractor from './CityBatchExtractor'

export default function Extractor({ user }: { user: User }) {
  const [mode, setMode] = useState<'business' | 'directory' | 'batch' | 'city-batch'>('business')
  return <>
    <div className="actions" role="group" aria-label="Extraction method">
      <button className="secondary" aria-pressed={mode === 'business'} onClick={() => setMode('business')}>Business Search</button>
      <button className="secondary" aria-pressed={mode === 'batch'} onClick={() => setMode('batch')}>Country Batch</button>
      <button className="secondary" aria-pressed={mode === 'city-batch'} onClick={() => setMode('city-batch')}>City Batch</button>
      <button className="secondary" aria-pressed={mode === 'directory'} onClick={() => setMode('directory')}>Website Directory</button>
    </div>
    {mode === 'business' ? <BusinessExtractor user={user} />
      : mode === 'batch' ? <CountryBatchExtractor user={user} />
      : mode === 'city-batch' ? <CityBatchExtractor user={user} />
      : <DirectoryExtractor user={user} />}
  </>
}

function BusinessExtractor({ user }: { user: User }) {
  const [countryText, setCountryText] = useState('')
  const [city, setCity] = useState('')
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState<{ input: SearchInput; check: SearchCheck } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  const operation = useRef<AbortController | null>(null)
  useEffect(() => () => operation.current?.abort(), [])
  const navigate = useNavigate()
  const client = useQueryClient()
  const countries = useQuery({ queryKey: ['countries', user.id], queryFn: ({ signal }) => api<Country[]>('/api/v1/countries', { signal }) })

  const normalizedCountry = countryText.trim().toLowerCase()
  const country = countries.data?.find(c => [c.code, c.name, `${c.name} (${c.code})`].some(value => value.toLowerCase() === normalizedCountry))?.code ?? ''
  const cityOptions = useQuery({
    queryKey: ['cities', user.id, country],
    queryFn: ({ signal }) => api<string[]>(`/api/v1/cities?country_code=${encodeURIComponent(country)}`, { signal }),
    enabled: Boolean(country),
    staleTime: 60 * 60 * 1000,
  })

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
    const input = { country_code: country, city: city.trim(), query: query.trim(), max_results: 100 }
    if (!countries.data?.some(c => c.code === country) || !input.city || !input.query) {
      setError('Select a country and enter a city and business search.'); return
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
          <SearchableSelect label="Country" value={countryText} options={(countries.data ?? []).map(c => ({ value: c.code, label: `${c.name} (${c.code})` }))} onChange={value => { setCountryText(value); setCity('') }} placeholder="Search countries…" />
          {country && cityOptions.isPending && cityOptions.isFetching ? <div className="city-loading" role="status" aria-live="polite"><span className="city-loading-spinner" aria-hidden="true" />Loading city suggestions…</div> : null}
          <SearchableSelect key={country} label="City" value={city} options={(cityOptions.data ?? []).map(name => ({ value: name, label: name }))} onChange={setCity} disabled={!country} allowCustom placeholder={country ? 'Search or enter a city…' : 'Select a country first'} />
          {country && cityOptions.isError && <p className="small muted">City suggestions unavailable. Enter a city manually. <button type="button" className="secondary" onClick={() => void cityOptions.refetch()}>Retry suggestions</button></p>}
          <p className="small muted">City suggestions: GeoNames (CC BY 4.0). Smaller towns can be entered manually.</p>
          <label>Business search<input required maxLength={250} value={query} onChange={e => setQuery(e.target.value)} autoComplete="off" placeholder="Enter business search…" /></label>
          <label>Maximum results<input type="number" value={100} readOnly disabled className="fixed-maximum" /></label>
          <p className="small muted">Paid requests are subject to worker limits. The actual number of businesses may be lower than requested.</p>
          <button className="primary" type="submit">{busy ? 'Checking search…' : 'Check and queue extraction'}</button>
        </fieldset>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {pending && <section className="notice" aria-labelledby="duplicate-title">
        <h2 id="duplicate-title">{pending.check.active_job ? 'Search already running or queued' : 'Previous search found'}</h2>
        <p>{pending.input.query} · {pending.input.city ? `${pending.input.city}, ${pending.input.country_code}` : `Country-wide · ${pending.input.country_code}`}</p>
        <p>{pending.check.active_job ? 'An active job already exists. A second job cannot be queued.' : 'Existing leads remain available in exports. Re-fetching uses additional Serper requests.'}</p>
        {pending.check.latest_job && <Link className="text-link" to={`/jobs/${pending.check.latest_job.id}`}>View existing job</Link>}
        <div className="actions"><button className="secondary" disabled={busy} onClick={() => setPending(null)}>Back</button>{pending.check.refetch_allowed && !pending.check.active_job && <button className="primary" disabled={busy} onClick={() => void confirmRefetch()}>{busy ? 'Submitting…' : 'Confirm paid re-fetch'}</button>}</div>
      </section>}
    </section>
  </>
}
