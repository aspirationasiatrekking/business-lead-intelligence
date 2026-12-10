import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, downloadFilteredExport, errorMessage } from '../api/client'
import type { ExportFormat } from '../api/client'
import { filteredExportFilename } from '../api/exportFilename'
import type { User } from '../api/types'
import { sessionKey } from '../auth/session'
import DirectoryExportPicker from '../components/DirectoryExportPicker'
import type { DirectoryGroup } from '../components/DirectoryExportPicker'

type ActualLocation = { country_code: string | null; city: string | null; business_count: number }

export default function FilteredExports({ user, mode }: { user: User; mode: 'actual' | 'directory' }) {
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef<AbortController | null>(null)
  useEffect(() => () => operation.current?.abort(), [])
  const client = useQueryClient()
  const locations = useQuery({ queryKey: ['actual-locations', user.id, offset], queryFn: ({ signal }) => api<{ items: ActualLocation[]; has_more: boolean }>(`/api/v1/actual-locations?limit=100&offset=${offset}`, { signal }), enabled: mode === 'actual' })
  const directories = useQuery({ queryKey: ['directories', user.id], queryFn: ({ signal }) => api<DirectoryGroup[]>('/api/v1/directories', { signal }), enabled: mode === 'directory' })
  const active = mode === 'actual' ? locations : directories
  const choices = mode === 'actual' ? (locations.data?.items ?? []).map(row => ({
    value: JSON.stringify([row.country_code, row.city]),
    label: `${row.country_code ?? 'Others'}${row.country_code ? ` / ${row.city ?? 'Unknown city'}` : ''} (${row.business_count} businesses)`,
    params: new URLSearchParams({ country_code: row.country_code ?? 'others', ...(row.city !== null && row.country_code !== null ? { city: row.city } : {}) }),
  })) : (directories.data ?? []).filter(row => row.business_count > 0).map(row => ({ value: row.directory_url, label: `${row.directory_url} (${row.business_count} businesses)`, params: new URLSearchParams({ directory_url: row.directory_url }) }))
  const choice = choices.find(row => row.value === selected)
  async function download(format: ExportFormat) {
    if (!choice || operation.current) return
    const controller = new AbortController(); operation.current = controller; setBusy(true); setError('')
    try {
      const blob = await downloadFilteredExport(choice.params, format, controller.signal)
      if (controller.signal.aborted) return
      const url = URL.createObjectURL(blob); const anchor = document.createElement('a')
      anchor.href = url; anchor.download = filteredExportFilename(choice.params, format); document.body.appendChild(anchor)
      try { anchor.click() } finally { anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000) }
    } catch (e) { if (!controller.signal.aborted) { setError(errorMessage(e)); if (e instanceof ApiError && (e.status === 401 || e.code === 'password_change_required')) void client.invalidateQueries({ queryKey: sessionKey }) } }
    finally { operation.current = null; if (!controller.signal.aborted) setBusy(false) }
  }
  return <section className="panel feature-form"><h1>{mode === 'actual' ? 'Actual business locations' : 'Directory exports'}</h1>
    <p className="muted">{mode === 'actual' ? 'Unique canonical businesses from completed or partial jobs. Others contains businesses without a known country.' : 'Find a stored website directory and download its unique businesses. No new search requests are made.'}</p>
    {active.isPending ? <p role="status">Loading filters…</p> : active.isError ? <p role="alert" className="error">{errorMessage(active.error)}</p> : <>
      {mode === 'directory' ? <DirectoryExportPicker groups={directories.data ?? []} selected={selected} disabled={busy} onChange={value => { setSelected(value); setError('') }} /> : <>
      <label>Export group<select value={selected} disabled={busy} onChange={e => { setSelected(e.target.value); setError('') }}><option value="">Select a group</option>{choices.map(row => <option key={row.value} value={row.value}>{row.label}</option>)}</select></label>
      {choices.length === 0 && <p>No stored results in this group.</p>}
      </>}
      {mode === 'actual' && <div className="actions"><button className="secondary" disabled={busy || offset === 0} onClick={() => { setSelected(''); setOffset(v => Math.max(0, v - 100)) }}>Previous groups</button><button className="secondary" disabled={busy || !locations.data?.has_more || offset >= 100000} onClick={() => { setSelected(''); setOffset(v => v + 100) }}>More groups</button></div>}
      <button className="secondary" disabled={busy || active.isFetching} onClick={() => void active.refetch()}>Refresh groups</button>
      <div className="actions"><button className="primary" disabled={busy || !choice} onClick={() => void download('xlsx')}>Download Excel</button><button className="secondary" disabled={busy || !choice} onClick={() => void download('csv')}>Download CSV</button></div>
    </>}
    {busy && <p role="status">Preparing download…</p>}{error && <p role="alert" className="error">{error}</p>}
  </section>
}
