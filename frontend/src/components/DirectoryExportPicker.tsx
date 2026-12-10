import { useState } from 'react'
import './DirectoryExportPicker.css'

export type DirectoryGroup = { directory_url: string; business_count: number }

const pageSize = 8

function directoryLabel(value: string) {
  try {
    const url = new URL(value)
    return { host: url.hostname.replace(/^www\./i, ''), path: url.pathname + url.search }
  } catch {
    return { host: 'Directory', path: value }
  }
}

export default function DirectoryExportPicker({ groups, selected, disabled, onChange }: {
  groups: DirectoryGroup[]; selected: string; disabled: boolean; onChange: (value: string) => void
}) {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const rows = groups.filter(group => group.business_count > 0).map(group => ({ ...group, ...directoryLabel(group.directory_url) }))
    .sort((a, b) => a.host.localeCompare(b.host) || a.path.localeCompare(b.path) || a.directory_url.localeCompare(b.directory_url))
  const terms = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const filtered = rows.filter(row => terms.every(term => row.directory_url.toLowerCase().includes(term)))
  const lastPage = Math.max(0, Math.ceil(filtered.length / pageSize) - 1)
  const currentPage = Math.min(page, lastPage)
  const visible = filtered.slice(currentPage * pageSize, (currentPage + 1) * pageSize)
  const choice = rows.find(row => row.directory_url === selected)

  return <div className="directory-export-picker">
    <label>Search directories<input type="search" placeholder="Search website, path or filter…" value={search} disabled={disabled} onChange={event => { setSearch(event.target.value); setPage(0); onChange('') }} /></label>
    <p className="small muted" role="status">{filtered.length} of {rows.length} directories</p>
    <fieldset disabled={disabled} className="directory-export-list">
      <legend className="small">Select a directory to export</legend>
      {visible.map(row => <label className={`directory-export-row${selected === row.directory_url ? ' directory-export-selected' : ''}`} key={row.directory_url}>
        <input type="radio" name="directory-export-group" value={row.directory_url} checked={selected === row.directory_url} onChange={() => onChange(row.directory_url)} />
        <span className="directory-export-description"><strong>{row.host}</strong><span className="small muted">{row.path}</span></span>
        <span className="directory-export-count">{row.business_count.toLocaleString()} <span className="small">{row.business_count === 1 ? 'business' : 'businesses'}</span></span>
      </label>)}
      {filtered.length === 0 && <p className="muted">{rows.length ? 'No matching directories.' : 'No stored directory results.'}</p>}
    </fieldset>
    {lastPage > 0 && <div className="actions">
      <button type="button" className="secondary" disabled={disabled || currentPage === 0} onClick={() => setPage(currentPage - 1)}>Previous directories</button>
      <span className="small muted">Page {currentPage + 1} of {lastPage + 1}</span>
      <button type="button" className="secondary" disabled={disabled || currentPage === lastPage} onClick={() => setPage(currentPage + 1)}>More directories</button>
    </div>}
    {choice && <div className="notice" aria-label="Selected directory"><strong>Selected: {choice.business_count.toLocaleString()} {choice.business_count === 1 ? 'business' : 'businesses'}</strong><p className="small">{choice.directory_url}</p><button type="button" className="secondary" disabled={disabled} onClick={() => onChange('')}>Clear selection</button></div>}
  </div>
}
