import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, ApiError, errorMessage } from '../api/client'
import type { BatchJobResponse, Job, JobPage, User } from '../api/types'
import { sessionKey } from '../auth/session'
import './CountryBatchExtractor.css'

const countries = [
  { code: 'AM', name: 'Armenia' },
  { code: 'AT', name: 'Austria' },
  { code: 'AZ', name: 'Azerbaijan' },
  { code: 'BY', name: 'Belarus' },
  { code: 'BE', name: 'Belgium' },
  { code: 'BA', name: 'Bosnia and Herzegovina' },
  { code: 'BG', name: 'Bulgaria' },
  { code: 'HR', name: 'Croatia' },
  { code: 'CY', name: 'Cyprus' },
  { code: 'CZ', name: 'Czech Republic (Czechia)' },
  { code: 'DK', name: 'Denmark' },
  { code: 'EE', name: 'Estonia' },
  { code: 'FI', name: 'Finland' },
  { code: 'FR', name: 'France' },
  { code: 'GE', name: 'Georgia' },
  { code: 'DE', name: 'Germany' },
  { code: 'GR', name: 'Greece' },
  { code: 'HU', name: 'Hungary' },
  { code: 'IS', name: 'Iceland' },
  { code: 'IE', name: 'Ireland' },
  { code: 'IT', name: 'Italy' },
  { code: 'KZ', name: 'Kazakhstan' },
  { code: 'LI', name: 'Liechtenstein' },
  { code: 'LT', name: 'Lithuania' },
  { code: 'LU', name: 'Luxembourg' },
  { code: 'MT', name: 'Malta' },
  { code: 'MD', name: 'Moldova' },
  { code: 'MC', name: 'Monaco' },
  { code: 'ME', name: 'Montenegro' },
  { code: 'NL', name: 'Netherlands' },
  { code: 'MK', name: 'North Macedonia' },
  { code: 'NO', name: 'Norway' },
  { code: 'PL', name: 'Poland' },
  { code: 'PT', name: 'Portugal' },
  { code: 'RO', name: 'Romania' },
  { code: 'RU', name: 'Russia' },
  { code: 'SM', name: 'San Marino' },
  { code: 'RS', name: 'Serbia' },
  { code: 'SK', name: 'Slovakia' },
  { code: 'SI', name: 'Slovenia' },
  { code: 'ES', name: 'Spain' },
  { code: 'SE', name: 'Sweden' },
  { code: 'CH', name: 'Switzerland' },
  { code: 'TR', name: 'Turkey' },
  { code: 'UA', name: 'Ukraine' },
  { code: 'GB', name: 'United Kingdom' },
] as const

const maximumResultsPerCountry = 100
const defaultQuery = 'outbound trekking and tour companies'

export default function CountryBatchExtractor({ user }: { user: User }) {
  const [selectedCodes, setSelectedCodes] = useState<string[]>(() => countries.map(country => country.code))
  const [query, setQuery] = useState(defaultQuery)
  const [maxResults, setMaxResults] = useState('100')
  const [confirmation, setConfirmation] = useState(false)
  const [batch, setBatch] = useState<BatchJobResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  const operation = useRef<AbortController | null>(null)
  const client = useQueryClient()

  useEffect(() => () => operation.current?.abort(), [])

  const jobIds = batch?.items.flatMap(item => item.job ? [item.job.id] : []) ?? []
  const trackedJobIds = new Set(jobIds)
  const progress = useQuery({
    queryKey: ['jobs', user.id, 'country-batch', jobIds],
    queryFn: ({ signal }) => api<JobPage>('/api/v1/jobs?limit=100', { signal }),
    enabled: jobIds.length > 0,
    initialData: batch ? {
      items: batch.items.flatMap(item => item.job ? [item.job] : []),
      limit: 100,
      offset: 0,
      has_more: false,
    } : undefined,
    refetchInterval: result => result.state.data?.items.some(job => trackedJobIds.has(job.id) && ['queued', 'running'].includes(job.status)) ? 5000 : false,
  })

  const latestJobs = new Map((progress.data?.items ?? []).map(job => [job.id, job]))
  const finishedCount = batch?.items.filter(item => {
    if (item.outcome === 'skipped') return true
    const job = item.job ? latestJobs.get(item.job.id) ?? item.job : null
    return job !== null && !['queued', 'running'].includes(job.status)
  }).length ?? 0

  function toggleCountry(code: string) {
    setSelectedCodes(current => current.includes(code)
      ? current.filter(selected => selected !== code)
      : countries.filter(country => current.includes(country.code) || country.code === code).map(country => country.code))
  }

  function reviewBatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const limit = Number(maxResults)
    if (selectedCodes.length === 0) {
      setError('Select at least one country.')
      return
    }
    if (!query.trim() || query.trim().length > 250) {
      setError('Enter a search phrase no longer than 250 characters.')
      return
    }
    if (!Number.isInteger(limit) || limit < 1 || limit > maximumResultsPerCountry) {
      setError(`Results per country must be between 1 and ${maximumResultsPerCountry}.`)
      return
    }
    setError('')
    setConfirmation(true)
  }

  async function queueBatch() {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    const controller = new AbortController()
    operation.current = controller
    const countryCodes = countries
      .filter(country => selectedCodes.includes(country.code))
      .map(country => country.code)
    try {
      const result = await api<BatchJobResponse>('/api/v1/jobs/batch', {
        method: 'POST',
        body: { country_codes: countryCodes, query: query.trim(), max_results: Number(maxResults) },
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setBatch(result)
      setConfirmation(false)
      await client.invalidateQueries({ queryKey: ['jobs', user.id] })
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(errorMessage(reason))
        if (reason instanceof ApiError && (reason.status === 401 || reason.code === 'password_change_required')) {
          void client.invalidateQueries({ queryKey: sessionKey })
        }
      }
    } finally {
      operation.current = null
      lock.current = false
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  const selectedCount = selectedCodes.length
  const requestedMaximum = selectedCount * Number(maxResults || 0)

  return <>
    <header className="page-heading">
      <p className="eyebrow">Workspace / Extractor</p>
      <h1>Search multiple countries</h1>
      <p className="muted">Queue one country-wide business search per country and monitor each job here.</p>
      <p className="small muted">A worker must be running separately; this page queues and monitors jobs but does not start the worker.</p>
    </header>
    <section className="panel feature-form">
      <h2>Batch search configuration</h2>
      <form className="form-stack" onSubmit={reviewBatch}>
        <fieldset disabled={busy || confirmation} className="form-stack">
          <label>Business search
            <input maxLength={250} value={query} onChange={event => setQuery(event.target.value)} autoComplete="off" />
          </label>
          <label>Maximum results per country
            <input type="number" min={1} max={maximumResultsPerCountry} value={maxResults} onChange={event => setMaxResults(event.target.value)} />
          </label>
          <p className="small muted">This is a result cap, not a guarantee or a price estimate. Provider usage varies; searches may return fewer results.</p>
          <div className="panel-heading">
            <strong>Countries ({selectedCount} selected)</strong>
            <div className="actions">
              <button type="button" className="secondary" onClick={() => setSelectedCodes(countries.map(country => country.code))}>Select all</button>
              <button type="button" className="secondary" onClick={() => setSelectedCodes([])}>Clear</button>
            </div>
          </div>
          <div className="batch-country-list">
            {countries.map(country => <label key={country.code} className="batch-country-option">
              <input
                type="checkbox"
                checked={selectedCodes.includes(country.code)}
                onChange={() => toggleCountry(country.code)}
              />
              <span>{country.name} <span className="muted">({country.code})</span></span>
            </label>)}
          </div>
          <p className="small muted">The list contains the 46 countries provided. City is intentionally blank so each query is scoped to the whole country.</p>
          <button className="primary" type="submit">Review batch</button>
        </fieldset>
      </form>

      {confirmation && <section className="notice" role="group" aria-label="Batch confirmation">
        <h3>Confirm paid searches</h3>
        <p>This will queue {selectedCount} country searches, up to {requestedMaximum} results total ({maxResults} per country). The existing worker processes queued jobs one at a time.</p>
        <p>Previously submitted or active matching searches will be skipped. This does not estimate provider charges.</p>
        <div className="actions">
          <button className="secondary" disabled={busy} onClick={() => setConfirmation(false)}>Back</button>
          <button className="primary" disabled={busy} onClick={() => void queueBatch()}>{busy ? 'Queueing…' : `Confirm and queue ${selectedCount} searches`}</button>
        </div>
      </section>}
      {error && <p role="alert" className="error">{error}</p>}
    </section>

    {batch && <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>Batch progress</h2>
          <p className="small muted">{finishedCount} of {batch.items.length} countries finished or skipped. Refreshes while jobs are queued or running.</p>
        </div>
        <div className="actions">
          <button className="secondary" disabled={progress.isFetching} onClick={() => void progress.refetch()}>Refresh</button>
          <Link className="primary" to="/exports">Open exports</Link>
          <button className="secondary" onClick={() => setBatch(null)}>Start another batch</button>
        </div>
      </div>
      {progress.isError && <p role="alert" className="error">Unable to refresh batch status: {errorMessage(progress.error)}</p>}
      <div className="table-scroll">
        <table className="job-history-table">
          <thead><tr><th>Country</th><th>Status</th><th>Results</th><th>Progress</th><th>Job</th></tr></thead>
          <tbody>{batch.items.map(item => {
            const job: Job | null = item.job ? latestJobs.get(item.job.id) ?? item.job : null
            const status = item.outcome === 'skipped' ? 'skipped' : job?.status ?? 'queued'
            return <tr key={item.country_code}>
              <td>{item.country_name} ({item.country_code})</td>
              <td><span className={`status status-${status}`}>{status}</span>{item.message && <p className="small muted">{item.message}</p>}</td>
              <td>{job?.result_count ?? '—'}</td>
              <td>{job?.progress ? `${job.progress.processed}${job.progress.total === null ? '' : ` / ${job.progress.total}`}` : '—'}</td>
              <td>{job && <Link className="text-link" to={`/jobs/${job.id}`}>Details</Link>}</td>
            </tr>
          })}</tbody>
        </table>
      </div>
      <p className="small muted">Jobs remain available in <Link className="text-link" to="/jobs">Job history</Link> if you leave this page.</p>
    </section>}
  </>
}
