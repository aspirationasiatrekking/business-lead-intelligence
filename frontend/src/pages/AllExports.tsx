import { useState } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, countAllExport, downloadAllExport, errorMessage } from '../api/client'
import type { ExportFormat } from '../api/client'
import type { Country, LeadGroupPage, User } from '../api/types'
import { sessionKey } from '../auth/session'

type TriState = '' | 'true' | 'false'
const extractionStatuses = ['pending', 'success', 'partial', 'failed', 'no_website', 'no_contacts']

function selectedValues(select: HTMLSelectElement): string[] {
  return Array.from(select.selectedOptions, option => option.value)
}

export default function AllExports({ user }: { user: User }) {
  const queryClient = useQueryClient()
  const [actualCountries, setActualCountries] = useState<string[]>([])
  const [requestedCountries, setRequestedCountries] = useState<string[]>([])
  const [groups, setGroups] = useState<string[]>([])
  const [sourceTypes, setSourceTypes] = useState<string[]>([])
  const [actualCity, setActualCity] = useState('')
  const [hasEmail, setHasEmail] = useState<TriState>('')
  const [hasPhone, setHasPhone] = useState<TriState>('')
  const [hasWebsite, setHasWebsite] = useState<TriState>('')
  const [completeContact, setCompleteContact] = useState(false)
  const [scoreMin, setScoreMin] = useState('')
  const [scoreMax, setScoreMax] = useState('')
  const [category, setCategory] = useState('')
  const [discoveryType, setDiscoveryType] = useState('')
  const [websiteStatus, setWebsiteStatus] = useState('')
  const [extractionStatus, setExtractionStatus] = useState('')
  const [verificationStatus, setVerificationStatus] = useState('')
  const [createdFrom, setCreatedFrom] = useState('')
  const [createdTo, setCreatedTo] = useState('')
  const [count, setCount] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const countries = useQuery({
    queryKey: ['countries', user.id],
    queryFn: ({ signal }) => api<Country[]>('/api/v1/countries', { signal }),
  })
  const leadGroups = useInfiniteQuery({
    queryKey: ['lead-groups', user.id, 'export-all'],
    queryFn: ({ signal, pageParam }) => api<LeadGroupPage>(`/api/v1/lead-groups?limit=100&offset=${pageParam}`, { signal }),
    initialPageParam: 0,
    getNextPageParam: page => page.has_more ? page.offset + page.limit : undefined,
  })
  const allGroups = leadGroups.data?.pages.flatMap(page => page.items) ?? []

  function filters(): URLSearchParams {
    const params = new URLSearchParams()
    actualCountries.forEach(value => params.append('actual_country_code', value))
    requestedCountries.forEach(value => params.append('requested_country_code', value))
    groups.forEach(value => params.append('lead_group_id', value))
    sourceTypes.forEach(value => params.append('source_type', value))
    if (actualCity.trim()) params.set('actual_city', actualCity.trim())
    if (hasEmail) params.set('has_email', hasEmail)
    if (hasPhone) params.set('has_phone', hasPhone)
    if (hasWebsite) params.set('has_website', hasWebsite)
    if (completeContact) params.set('complete_contact', 'true')
    if (scoreMin) params.set('lead_score_min', scoreMin)
    if (scoreMax) params.set('lead_score_max', scoreMax)
    if (category.trim()) params.set('category', category.trim())
    if (discoveryType) params.set('discovery_type', discoveryType)
    if (websiteStatus) params.set('website_status', websiteStatus)
    if (extractionStatus) params.set('extraction_status', extractionStatus)
    if (verificationStatus) params.set('verification_status', verificationStatus)
    if (createdFrom) params.set('created_from', createdFrom)
    if (createdTo) params.set('created_to', createdTo)
    return params
  }

  function changed() {
    setCount(null)
    setNotice('')
    setError('')
  }

  async function countMatches() {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await countAllExport(filters())
      setCount(result.record_count)
      setNotice(`${result.record_count} matching businesses.`)
    } catch (reason) {
      setError(errorMessage(reason))
      if (reason instanceof ApiError && (reason.status === 401 || reason.code === 'password_change_required')) {
        await queryClient.invalidateQueries({ queryKey: sessionKey })
      }
    } finally {
      setBusy(false)
    }
  }

  async function download(format: ExportFormat) {
    if (busy || count === null || count === 0) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await downloadAllExport(filters(), format)
      const url = URL.createObjectURL(result.blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `business-leads-all.${format}`
      document.body.appendChild(anchor)
      try {
        anchor.click()
      } finally {
        anchor.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
      setCount(result.rowCount)
      setNotice(`Exported ${result.rowCount} businesses.`)
    } catch (reason) {
      setError(errorMessage(reason))
      if (reason instanceof ApiError && (reason.status === 401 || reason.code === 'password_change_required')) {
        await queryClient.invalidateQueries({ queryKey: sessionKey })
      }
    } finally {
      setBusy(false)
    }
  }

  const unavailable = countries.isPending || leadGroups.isPending || busy
  return <>
    <header className="page-heading">
      <p className="eyebrow">Workspace / Exports</p>
      <h1>Export all businesses</h1>
      <p className="muted">Combine filters with AND. Multiple countries, sources, or groups match any selected value within that filter. Results are distinct canonical businesses.</p>
    </header>
    <section className="panel feature-form">
      <h2>Filters</h2>
      {(countries.isError || leadGroups.isError) && <p role="alert" className="error">Unable to load filter options. Refresh the page and try again.</p>}
      <label>Actual business countries
        <select multiple size={5} value={actualCountries} disabled={unavailable || countries.isError} onChange={event => { setActualCountries(selectedValues(event.currentTarget)); changed() }}>
          {(countries.data ?? []).map(country => <option key={country.code} value={country.code}>{country.name} ({country.code})</option>)}
        </select>
      </label>
      <label>Actual business city<input maxLength={512} value={actualCity} disabled={unavailable} onChange={event => { setActualCity(event.target.value); changed() }} placeholder="Optional; exact city" /></label>
      <label>Requested search countries
        <select multiple size={5} value={requestedCountries} disabled={unavailable || countries.isError} onChange={event => { setRequestedCountries(selectedValues(event.currentTarget)); changed() }}>
          {(countries.data ?? []).map(country => <option key={country.code} value={country.code}>{country.name} ({country.code})</option>)}
        </select>
      </label>
      <label>Custom lead groups
        <select multiple size={4} value={groups} disabled={unavailable || leadGroups.isError} onChange={event => { setGroups(selectedValues(event.currentTarget)); changed() }}>
          {allGroups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
        </select>
        {leadGroups.hasNextPage && <button type="button" className="secondary" disabled={unavailable} onClick={() => void leadGroups.fetchNextPage()}>Load more groups</button>}
      </label>
      <div className="form-grid">
        <label>Has email<select value={hasEmail} disabled={unavailable} onChange={event => { setHasEmail(event.target.value as TriState); changed() }}><option value="">Any</option><option value="true">Yes</option><option value="false">No</option></select></label>
        <label>Has phone<select value={hasPhone} disabled={unavailable} onChange={event => { setHasPhone(event.target.value as TriState); changed() }}><option value="">Any</option><option value="true">Yes</option><option value="false">No</option></select></label>
        <label>Has website<select value={hasWebsite} disabled={unavailable} onChange={event => { setHasWebsite(event.target.value as TriState); changed() }}><option value="">Any</option><option value="true">Yes</option><option value="false">No</option></select></label>
      </div>
      <label className="small"><input type="checkbox" checked={completeContact} disabled={unavailable} onChange={event => { setCompleteContact(event.target.checked); changed() }} /> Complete contact: email, phone, and website are all present</label>
      <div className="form-grid">
        <label>Lead score minimum<input type="number" min={0} max={100} value={scoreMin} disabled={unavailable} onChange={event => { setScoreMin(event.target.value); changed() }} /></label>
        <label>Lead score maximum<input type="number" min={0} max={100} value={scoreMax} disabled={unavailable} onChange={event => { setScoreMax(event.target.value); changed() }} /></label>
        <label>Business category contains<input maxLength={256} value={category} disabled={unavailable} onChange={event => { setCategory(event.target.value); changed() }} /></label>
      </div>
      <div className="form-grid">
        <label>Source type
          <select multiple size={3} value={sourceTypes} disabled={unavailable} onChange={event => { setSourceTypes(selectedValues(event.currentTarget)); changed() }}>
            <option value="discovery">Discovery</option><option value="website">Website</option><option value="contact_page">Contact page</option>
          </select>
        </label>
        <label>Discovery source<select value={discoveryType} disabled={unavailable} onChange={event => { setDiscoveryType(event.target.value); changed() }}><option value="">Any</option><option value="business_search">Business search</option><option value="website_directory">Website directory</option></select></label>
        <label>Website status<select value={websiteStatus} disabled={unavailable} onChange={event => { setWebsiteStatus(event.target.value); changed() }}><option value="">Any</option><option value="unknown">Unknown</option><option value="accepted">Accepted</option><option value="ambiguous">Ambiguous</option><option value="unverified">Unverified</option></select></label>
        <label>Contact discovery status<select value={extractionStatus} disabled={unavailable} onChange={event => { setExtractionStatus(event.target.value); changed() }}><option value="">Any</option>{extractionStatuses.map(status => <option key={status} value={status}>{status.replace('_', ' ')}</option>)}</select></label>
        <label>Verification status<select value={verificationStatus} disabled={unavailable} onChange={event => { setVerificationStatus(event.target.value); changed() }}><option value="">Any</option><option value="unknown">Unknown</option><option value="verified">Verified</option><option value="unverified">Unverified</option></select></label>
      </div>
      <div className="form-grid">
        <label>Created from<input type="date" value={createdFrom} disabled={unavailable} onChange={event => { setCreatedFrom(event.target.value); changed() }} /></label>
        <label>Created through<input type="date" value={createdTo} disabled={unavailable} onChange={event => { setCreatedTo(event.target.value); changed() }} /></label>
      </div>
      <p className="muted small">“Business status” is represented by the existing website and contact-discovery statuses. The database has no active/inactive business-status field. Requested search country and actual business country are separate filters.</p>
      <div className="actions">
        <button type="button" className="primary" disabled={unavailable} onClick={() => void countMatches()}>{busy ? 'Working…' : 'Count matching businesses'}</button>
        <button type="button" className="secondary" disabled={unavailable || count === null || count === 0} onClick={() => void download('xlsx')}>Download Excel</button>
        <button type="button" className="secondary" disabled={unavailable || count === null || count === 0} onClick={() => void download('csv')}>Download CSV</button>
      </div>
      {busy && <p role="status">Preparing result…</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </section>
  </>
}
