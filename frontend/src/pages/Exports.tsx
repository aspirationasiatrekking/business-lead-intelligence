import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, downloadExport, errorMessage } from '../api/client'
import type { ExportFormat } from '../api/client'
import type { Country, CountryExportCount, LocationPage, User } from '../api/types'
import { sessionKey } from '../auth/session'
import SearchableSelect from '../components/SearchableSelect'
import FilteredExports from './FilteredExports'
import AllExports from './AllExports'

const pageSize = 100

export default function Exports({ user }: { user: User }) {
  const [mode, setMode] = useState<'requested' | 'actual' | 'directory' | 'all'>('requested')
  return <>
    <div className="actions" role="group" aria-label="Export method">
      <button className="secondary" aria-pressed={mode === 'requested'} onClick={() => setMode('requested')}>Requested location</button>
      <button className="secondary" aria-pressed={mode === 'actual'} onClick={() => setMode('actual')}>Actual location / Others</button>
      <button className="secondary" aria-pressed={mode === 'directory'} onClick={() => setMode('directory')}>Website directory</button>
      <button className="secondary" aria-pressed={mode === 'all'} onClick={() => setMode('all')}>Export all businesses</button>
    </div>
    {mode === 'requested' ? <RequestedExports user={user} /> : mode === 'all' ? <AllExports user={user} /> : <FilteredExports key={mode} user={user} mode={mode} />}
  </>
}

function RequestedExports({ user }: { user: User }) {
  const [countryText, setCountryText] = useState('')
  const [city, setCity] = useState('')
  const [scope, setScope] = useState<'country' | 'city'>('country')
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const lock = useRef(false)
  const operation = useRef<AbortController | null>(null)
  useEffect(() => () => operation.current?.abort(), [])
  const client = useQueryClient()
  const countries = useQuery({ queryKey: ['countries', user.id], queryFn: ({ signal }) => api<Country[]>('/api/v1/countries', { signal }) })
  const normalizedCountry = countryText.trim().toLowerCase()
  const country = countries.data?.find(c => [c.code, c.name, `${c.name} (${c.code})`].some(value => value.toLowerCase() === normalizedCountry))?.code ?? ''
  const params = new URLSearchParams({ country_code: country, limit: String(pageSize), offset: String(offset) })
  const locations = useQuery({ queryKey: ['locations', user.id, country, offset], queryFn: ({ signal }) => api<LocationPage>(`/api/v1/locations?${params}`, { signal }), enabled: country !== '' })
  const countryCount = useQuery({ queryKey: ['country-export-count', user.id, country], queryFn: ({ signal }) => api<CountryExportCount>(`/api/v1/country-export-count?country_code=${encodeURIComponent(country)}`, { signal }), enabled: country !== '' && scope === 'country' })
  const selected = locations.data?.items.find(l => l.city === city)
  async function download(format: ExportFormat) {
    const eligible = scope === 'country' ? (countryCount.data?.business_count ?? 0) > 0 : Boolean(selected)
    if (!eligible || lock.current) return
    lock.current = true; setBusy(true); setError(''); setMessage('')
    const controller = new AbortController(); operation.current = controller
    try {
      const blob = await downloadExport(country, scope === 'country' ? null : selected!.city, format, controller.signal)
      if (controller.signal.aborted) return
      // Never use an untrusted response filename as a path.
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = `leads-${country}.${format}`
      document.body.appendChild(a)
      try { a.click(); setMessage('Download requested. Check your browser downloads.') } finally { a.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000) }
    } catch (e) {
      if (controller.signal.aborted) return
      setError(errorMessage(e))
      if (e instanceof ApiError && (e.status === 401 || e.code === 'password_change_required')) void client.invalidateQueries({ queryKey: sessionKey })
    } finally { operation.current = null; lock.current = false; if (!controller.signal.aborted) setBusy(false) }
  }
  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Exports</p><h1>Export center</h1><p className="muted">Download unique stored businesses by requested search location. No new Serper requests are made.</p></header>
    <section className="panel feature-form"><h2>Select export location</h2>
      {countries.isError && <p role="alert" className="error">{errorMessage(countries.error)} <button className="secondary" onClick={() => void countries.refetch()}>Retry</button></p>}
      <SearchableSelect label="Country" value={countryText} options={(countries.data ?? []).map(c => ({ value: c.code, label: `${c.name} (${c.code})` }))} disabled={busy || countries.isPending || countries.isError} onChange={value => { setCountryText(value); setCity(''); setOffset(0); setMessage(''); setError('') }} placeholder="Search countries…" />
      {country && <>
        <label>Export scope<select disabled={busy} value={scope} onChange={e => { setScope(e.target.value as 'country' | 'city'); setCity(''); setMessage(''); setError('') }}><option value="country">Entire country</option><option value="city">Specific city</option></select></label>
        {scope === 'country' && (
          countryCount.isPending ? <p role="status">Counting eligible businesses…</p> :
          countryCount.isError ? <p role="alert" className="error">{errorMessage(countryCount.error)} <button className="secondary" onClick={() => void countryCount.refetch()}>Retry</button></p> :
          <p className="notice">{countryCount.data.business_count} unique stored businesses eligible for a country-wide export.</p>
        )}
        {scope === 'city' && <>
        {locations.isPending ? <p role="status">Loading locations…</p> : locations.isError ? <p role="alert" className="error">{errorMessage(locations.error)} <button className="secondary" onClick={() => void locations.refetch()}>Retry</button></p> : <>
          <label>City<select disabled={busy} value={city} onChange={e => { setCity(e.target.value); setMessage(''); setError('') }}><option value="">Select a stored city</option>{locations.data.items.map(l => <option key={l.city} value={l.city}>{l.city} ({l.business_count} businesses)</option>)}</select></label>
          {locations.data.items.length === 0 && <p className="muted">No stored businesses on this page.</p>}
          <div className="actions"><button className="secondary" disabled={busy || offset === 0} onClick={() => { setCity(''); setOffset(v => Math.max(0, v - pageSize)) }}>Previous cities</button><span className="small muted">Page {offset / pageSize + 1}</span><button className="secondary" disabled={busy || !locations.data.has_more || offset + pageSize > 100000} onClick={() => { setCity(''); setOffset(v => v + pageSize) }}>More cities</button></div>
          <button className="secondary" disabled={busy || locations.isFetching} onClick={() => void locations.refetch()}>Refresh locations</button>
        </>}
        </>}
      </>}
      {scope === 'city' && selected && <p className="notice">{selected.business_count} unique stored businesses currently available in {selected.city}. Counts may change if jobs complete.</p>}
      <div className="actions"><button className="primary" disabled={busy || (scope === 'country' ? countryCount.isPending || countryCount.isError || (countryCount.data?.business_count ?? 0) === 0 : !selected || locations.isError)} onClick={() => void download('xlsx')}>Download Excel</button><button className="secondary" disabled={busy || (scope === 'country' ? countryCount.isPending || countryCount.isError || (countryCount.data?.business_count ?? 0) === 0 : !selected || locations.isError)} onClick={() => void download('csv')}>Download CSV</button></div>
      {busy && <p role="status">Preparing download…</p>}{error && <p role="alert" className="error">{error}</p>}{message && <p role="status" className="muted">{message}</p>}
    </section>
  </>
}
