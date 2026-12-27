import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, downloadLeadGroup, errorMessage } from '../api/client'
import type { ExportFormat } from '../api/client'
import type { LeadGroup, LeadGroupPage, LeadGroupMembers, StoredBusinessPage, User } from '../api/types'

const PAGE_SIZE = 100

export default function LeadGroups(_props: { user: User }) {
  const client = useQueryClient()
  const [offset, setOffset] = useState(0)
  const [selectedId, setSelectedId] = useState('')
  const [editing, setEditing] = useState<LeadGroup | 'create' | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const groups = useQuery({
    queryKey: ['lead-groups', offset],
    queryFn: ({ signal }) => api<LeadGroupPage>(`/api/v1/lead-groups?limit=${PAGE_SIZE}&offset=${offset}`, { signal }),
  })
  async function refresh(message: string) {
    setNotice(message)
    setEditing(null)
    await client.invalidateQueries({ queryKey: ['lead-groups'] })
  }
  async function removeGroup(group: LeadGroup) {
    if (!window.confirm(`Delete "${group.name}" and its memberships?`)) return
    setError('')
    try {
      await api<void>(`/api/v1/lead-groups/${group.id}`, { method: 'DELETE' })
      if (selectedId === group.id) setSelectedId('')
      await refresh('Lead group deleted.')
    } catch (e) {
      setError(errorMessage(e))
    }
  }
  return <>
    <header className="page-heading"><p className="eyebrow">Workspace / Lead groups</p><h1>Custom lead groups</h1><p className="muted">Manage shared collections of canonical stored businesses.</p></header>
    {notice && <p className="notice" role="status">{notice}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {editing && <LeadGroupEditor editing={editing} onCancel={() => setEditing(null)} onChanged={refresh} />}
    <section className="panel">
      <div className="panel-heading"><div><h2>Groups</h2><p className="muted small">Shared with authorized workspace employees.</p></div><button className="primary" type="button" disabled={editing !== null} onClick={() => setEditing('create')}>Create group</button></div>
      {groups.isPending && <p role="status">Loading groups…</p>}
      {groups.isError && <p className="error" role="alert">{errorMessage(groups.error)} <button className="secondary" onClick={() => void groups.refetch()}>Retry</button></p>}
      {groups.data && <>
        {groups.data.items.length === 0 ? <p className="muted">No lead groups yet.</p> : <div className="table-scroll"><table><thead><tr><th>Name</th><th>Businesses</th><th>Actions</th></tr></thead><tbody>{groups.data.items.map(group => <tr key={group.id}><td><button className="secondary" type="button" onClick={() => setSelectedId(selectedId === group.id ? '' : group.id)}>{group.name}</button>{group.description && <div className="muted small">{group.description}</div>}</td><td>{group.business_count}</td><td><div className="actions"><button className="secondary" type="button" onClick={() => setEditing(group)}>Edit</button><button className="secondary" type="button" onClick={() => void removeGroup(group)}>Delete</button></div></td></tr>)}</tbody></table></div>}
        <div className="actions"><button className="secondary" disabled={offset === 0} onClick={() => setOffset(v => Math.max(0, v - PAGE_SIZE))}>Previous</button><span className="muted small">Page {Math.floor(offset / PAGE_SIZE) + 1}</span><button className="secondary" disabled={!groups.data.has_more} onClick={() => setOffset(v => v + PAGE_SIZE)}>Next</button></div>
      </>}
    </section>
    {selectedId && <LeadGroupDetail group={groups.data?.items.find(item => item.id === selectedId)} />}
  </>
}

function LeadGroupEditor({ editing, onCancel, onChanged }: { editing: LeadGroup | 'create'; onCancel: () => void; onChanged: (message: string) => Promise<void> }) {
  const [name, setName] = useState(editing === 'create' ? '' : editing.name)
  const [description, setDescription] = useState(editing === 'create' ? '' : editing.description ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submitting = useRef(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    submitting.current = true
    setBusy(true); setError('')
    try {
      if (editing === 'create') await api<LeadGroup>('/api/v1/lead-groups', { method: 'POST', body: { name: name.trim(), description: description.trim() || null } })
      else await api<LeadGroup>(`/api/v1/lead-groups/${editing.id}`, { method: 'PATCH', body: { name: name.trim(), description: description.trim() || null } })
      await onChanged(editing === 'create' ? 'Lead group created.' : 'Lead group updated.')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }
  return <section className="panel feature-form"><h2>{editing === 'create' ? 'Create lead group' : 'Edit lead group'}</h2><form className="form-stack" onSubmit={submit}><label>Name<input required minLength={1} maxLength={100} value={name} onChange={e => setName(e.target.value)} disabled={busy} /></label><label>Description<textarea maxLength={1000} value={description} onChange={e => setDescription(e.target.value)} disabled={busy} /></label>{error && <p className="error" role="alert">{error}</p>}<div className="actions"><button className="primary" disabled={busy}>{busy ? 'Saving…' : editing === 'create' ? 'Create' : 'Save'}</button><button className="secondary" type="button" disabled={busy} onClick={onCancel}>Cancel</button></div></form></section>
}

function LeadGroupDetail({ group }: { group: LeadGroup | undefined }) {
  const client = useQueryClient()
  const [memberOffset, setMemberOffset] = useState(0)
  const [businessOffset, setBusinessOffset] = useState(0)
  const [selected, setSelected] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef(false)
  const members = useQuery({
    queryKey: ['lead-group-members', group?.id, memberOffset],
    queryFn: ({ signal }) => api<LeadGroupMembers>(`/api/v1/lead-groups/${group!.id}/members?limit=${PAGE_SIZE}&offset=${memberOffset}`, { signal }),
    enabled: Boolean(group),
  })
  const businesses = useQuery({
    queryKey: ['stored-businesses', businessOffset],
    queryFn: ({ signal }) => api<StoredBusinessPage>(`/api/v1/businesses?limit=${PAGE_SIZE}&offset=${businessOffset}`, { signal }),
  })
  if (!group) return null
  const activeGroup = group
  async function addMembers() {
    if (operation.current || selected.length === 0) return
    operation.current = true
    setBusy(true); setError('')
    try {
      await api<void>(`/api/v1/lead-groups/${activeGroup.id}/members`, { method: 'POST', body: { business_ids: selected } })
      setSelected([])
      await client.invalidateQueries({ queryKey: ['lead-groups'] })
      await client.invalidateQueries({ queryKey: ['lead-group-members', activeGroup.id] })
    } catch (e) { setError(errorMessage(e)) } finally { operation.current = false; setBusy(false) }
  }
  async function removeMember(id: string) {
    if (operation.current) return
    operation.current = true
    setBusy(true); setError('')
    try {
      await api<void>(`/api/v1/lead-groups/${activeGroup.id}/members`, { method: 'DELETE', body: { business_ids: [id] } })
      await client.invalidateQueries({ queryKey: ['lead-groups'] })
      await client.invalidateQueries({ queryKey: ['lead-group-members', activeGroup.id] })
    } catch (e) { setError(errorMessage(e)) } finally { operation.current = false; setBusy(false) }
  }
  async function download(format: ExportFormat) {
    if (operation.current) return
    operation.current = true
    setBusy(true); setError('')
    try {
      const blob = await downloadLeadGroup(activeGroup.id, format)
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `lead-group-${activeGroup.id}.${format}`
      document.body.appendChild(anchor)
      try { anchor.click() } finally { anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000) }
    } catch (e) { setError(errorMessage(e)) } finally { operation.current = false; setBusy(false) }
  }
  return <section className="panel">
    <div className="panel-heading"><div><h2>{group.name}</h2><p className="muted small">Members and available stored businesses</p></div><div className="actions"><button className="secondary" disabled={busy || (group.business_count === 0)} onClick={() => void download('xlsx')}>Download Excel</button><button className="secondary" disabled={busy || (group.business_count === 0)} onClick={() => void download('csv')}>Download CSV</button></div></div>
    {error && <p className="error" role="alert">{error}</p>}
    <h3>Members</h3>
    {members.isPending && <p role="status">Loading members…</p>}
    {members.isError && <p className="error" role="alert">{errorMessage(members.error)}</p>}
    {members.data && (members.data.items.length === 0 ? <p className="muted">This group is empty.</p> : <div className="table-scroll"><table><thead><tr><th>Business</th><th>Location</th><th>Action</th></tr></thead><tbody>{members.data.items.map(member => <tr key={member.id}><td>{member.name}</td><td>{[member.city, member.country_code].filter(Boolean).join(', ') || 'Unknown'}</td><td><button className="secondary" disabled={busy} onClick={() => void removeMember(member.id)}>Remove</button></td></tr>)}</tbody></table></div>)}
    {members.data && <div className="actions"><button className="secondary" disabled={memberOffset === 0} onClick={() => setMemberOffset(v => Math.max(0, v - PAGE_SIZE))}>Previous members</button><button className="secondary" disabled={!members.data.has_more} onClick={() => setMemberOffset(v => v + PAGE_SIZE)}>Next members</button></div>}
    <h3>Add stored businesses</h3>
    {businesses.isPending && <p role="status">Loading businesses…</p>}
    {businesses.isError && <p className="error" role="alert">{errorMessage(businesses.error)}</p>}
    {businesses.data && <>{businesses.data.items.map(business => <label key={business.id} className="small"><input type="checkbox" disabled={busy} checked={selected.includes(business.id)} onChange={e => setSelected(values => e.target.checked ? [...values, business.id] : values.filter(id => id !== business.id))} /> {business.name} {[business.city, business.country_code].filter(Boolean).join(', ') && ` — ${[business.city, business.country_code].filter(Boolean).join(', ')}`}</label>)}<div className="actions"><button className="primary" disabled={busy || selected.length === 0} onClick={() => void addMembers()}>Add selected</button><button className="secondary" disabled={businessOffset === 0} onClick={() => setBusinessOffset(v => Math.max(0, v - PAGE_SIZE))}>Previous businesses</button><button className="secondary" disabled={!businesses.data.has_more} onClick={() => setBusinessOffset(v => v + PAGE_SIZE)}>Next businesses</button></div></>}
  </section>
}
