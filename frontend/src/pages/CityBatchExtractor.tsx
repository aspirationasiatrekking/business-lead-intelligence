import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, ApiError, errorMessage } from '../api/client'
import type { BatchCityJobResponse, Country, Job, JobPage, User } from '../api/types'
import { sessionKey } from '../auth/session'
import SearchableSelect from '../components/SearchableSelect'

const defaultQuery = 'outbound trekking and tour companies'
const maximumCities = 50
const maximumResults = 100

export default function CityBatchExtractor({ user }: { user: User }) {
  const [country, setCountry] = useState('')
  const [citiesText, setCitiesText] = useState('')
  const [query, setQuery] = useState(defaultQuery)
  const [maxResults, setMaxResults] = useState('100')
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [batch, setBatch] = useState<BatchCityJobResponse | null>(null)
  const lock = useRef(false)
  const operation = useRef<AbortController | null>(null)
  const client = useQueryClient()
  useEffect(() => () => operation.current?.abort(), [])

  const countries = useQuery({ queryKey: ['countries', user.id], queryFn: ({ signal }) => api<Country[]>('/api/v1/countries', { signal }) })
  const countryCode = countries.data?.find(item => [item.code, item.name, `${item.name} (${item.code})`].some(value => value.toLowerCase() === country.trim().toLowerCase()))?.code ?? ''
  const cities = [...new Map(citiesText.split(/[\n,;]+/).map(city => city.trim()).filter(Boolean).map(city => [city.toLocaleLowerCase(), city])).values()]
  const jobIds = batch?.items.flatMap(item => item.job ? [item.job.id] : []) ?? []
  const tracked = new Set(jobIds)
  const progress = useQuery({
    queryKey: ['jobs', user.id, 'city-batch', jobIds],
    queryFn: ({ signal }) => api<JobPage>('/api/v1/jobs?limit=100', { signal }),
    enabled: jobIds.length > 0,
    initialData: batch ? { items: batch.items.flatMap(item => item.job ? [item.job] : []), limit: 100, offset: 0, has_more: false } : undefined,
    refetchInterval: result => result.state.data?.items.some(job => tracked.has(job.id) && ['queued', 'running'].includes(job.status)) ? 5000 : false,
  })
  const latest = new Map((progress.data?.items ?? []).map(job => [job.id, job]))
  const finished = batch?.items.filter(item => item.outcome === 'skipped' || (item.job && !['queued', 'running'].includes((latest.get(item.job.id) ?? item.job).status))).length ?? 0

  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!countryCode) return setError('Select a country.')
    if (!cities.length || cities.length > maximumCities) return setError(`Enter between 1 and ${maximumCities} cities.`)
    if (!query.trim() || query.trim().length > 250) return setError('Enter a search phrase no longer than 250 characters.')
    if (cities.some(city => city.length > 100)) return setError('Each city must be 100 characters or fewer.')
    if (!Number.isInteger(Number(maxResults)) || Number(maxResults) < 1 || Number(maxResults) > maximumResults) return setError(`Results per city must be between 1 and ${maximumResults}.`)
    setError(''); setConfirming(true)
  }

  async function queue() {
    if (lock.current) return
    lock.current = true; setBusy(true); setError('')
    const controller = new AbortController(); operation.current = controller
    try {
      const result = await api<BatchCityJobResponse>('/api/v1/jobs/batch-cities', {
        method: 'POST', body: { country_code: countryCode, cities, query: query.trim(), max_results: Number(maxResults) }, signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setBatch(result); setConfirming(false)
      await client.invalidateQueries({ queryKey: ['jobs', user.id] })
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(errorMessage(reason))
        if (reason instanceof ApiError && (reason.status === 401 || reason.code === 'password_change_required')) void client.invalidateQueries({ queryKey: sessionKey })
      }
    } finally { operation.current = null; lock.current = false; if (!controller.signal.aborted) setBusy(false) }
  }

  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Extractor</p><h1>Search multiple cities</h1><p className="muted">Queue one independent city-level search per city, all using the same country and business query.</p><p className="small muted">A worker must be running separately; this page queues and monitors jobs but does not start the worker.</p></header>
    <section className="panel feature-form">
      <h2>City batch configuration</h2>
      {countries.isError && <p role="alert" className="error">{errorMessage(countries.error)}</p>}
      <form className="form-stack" onSubmit={review}>
        <fieldset disabled={busy || confirming || countries.isPending || countries.isError} className="form-stack">
          <SearchableSelect label="Country" value={country} options={(countries.data ?? []).map(item => ({ value: item.code, label: `${item.name} (${item.code})` }))} onChange={setCountry} placeholder="Select a country…" />
          <label>Cities (one per line, or separated by commas)<textarea rows={6} value={citiesText} onChange={event => setCitiesText(event.target.value)} placeholder={'London\nManchester\nBirmingham'} /></label>
          <p className="small muted">{cities.length} unique city searches. Up to {maximumCities} cities per batch.</p>
          <label>Business search<input maxLength={250} value={query} onChange={event => setQuery(event.target.value)} /></label>
          <label>Maximum results per city<input type="number" min={1} max={maximumResults} value={maxResults} onChange={event => setMaxResults(event.target.value)} /></label>
          <p className="small muted">This is a result cap, not a guarantee or price estimate. Each city creates a separate search job.</p>
          <button className="primary" type="submit">Review city batch</button>
        </fieldset>
      </form>
      {confirming && <section className="notice" role="group" aria-label="City batch confirmation"><h3>Confirm paid searches</h3><p>This will queue {cities.length} city searches in {countries.data?.find(item => item.code === countryCode)?.name ?? country}, up to {cities.length * Number(maxResults)} results total.</p><p>Matching active or previous searches will be skipped. Each city has its own job, status, and retry path.</p><div className="actions"><button className="secondary" disabled={busy} onClick={() => setConfirming(false)}>Back</button><button className="primary" disabled={busy} onClick={() => void queue()}>{busy ? 'Queueing…' : `Confirm and queue ${cities.length} searches`}</button></div></section>}
      {error && <p role="alert" className="error">{error}</p>}
    </section>
    {batch && <section className="panel"><div className="panel-heading"><div><h2>City batch progress</h2><p className="small muted">{finished} of {batch.items.length} cities finished or skipped.</p></div><div className="actions"><button className="secondary" disabled={progress.isFetching} onClick={() => void progress.refetch()}>Refresh</button><Link className="primary" to="/exports">Open exports</Link><button className="secondary" onClick={() => setBatch(null)}>Start another batch</button></div></div>
      {progress.isError && <p role="alert" className="error">Unable to refresh batch status: {errorMessage(progress.error)}</p>}
      <div className="table-scroll"><table className="job-history-table"><thead><tr><th>City</th><th>Status</th><th>Results</th><th>Progress</th><th>Job</th></tr></thead><tbody>{batch.items.map(item => { const job: Job | null = item.job ? latest.get(item.job.id) ?? item.job : null; const status = item.outcome === 'skipped' ? 'skipped' : job?.status ?? 'queued'; return <tr key={item.city}><td>{item.city}</td><td><span className={`status status-${status}`}>{status}</span>{item.message && <p className="small muted">{item.message}</p>}</td><td>{job?.result_count ?? '—'}</td><td>{job?.progress ? `${job.progress.processed}${job.progress.total === null ? '' : ` / ${job.progress.total}`}` : '—'}</td><td>{job && <Link className="text-link" to={`/jobs/${job.id}`}>Details</Link>}</td></tr> })}</tbody></table></div>
      <p className="small muted">Jobs remain available in <Link className="text-link" to="/jobs">Job history</Link> after leaving this page.</p></section>}
  </>
}
