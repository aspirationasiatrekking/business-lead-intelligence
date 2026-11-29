import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, errorMessage } from '../api/client'
import type { Employee, EmployeePage, User } from '../api/types'
import { sessionKey } from '../auth/session'

type Action = { kind: 'create' } | { kind: 'rename' | 'reset' | 'toggle'; employee: Employee }
const PAGE_SIZE = 20
const usersPath = '/api/v1/admin/users'

export default function Employees({ user }: { user: User }) {
  // Navigation is not an authorization boundary. The backend independently
  // authenticates and authorizes every administrator request.
  if (user.role !== 'admin' || user.must_change_password) {
    return <section className="panel"><h1>Access denied</h1><p>Administrator access is required.</p></section>
  }
  return <EmployeeDirectory key={user.id} />
}

function EmployeeDirectory() {
  const client = useQueryClient()
  const [offset, setOffset] = useState(0)
  const [action, setAction] = useState<Action | null>(null)
  const [notice, setNotice] = useState('')
  const employees = useQuery({
    queryKey: ['employees', offset],
    queryFn: ({ signal }) => api<EmployeePage>(`${usersPath}?limit=${PAGE_SIZE}&offset=${offset}`, { signal }),
  })
  function open(next: Action) { setNotice(''); setAction(next) }
  async function changed(message: string) {
    setAction(null)
    setNotice(message)
    await client.invalidateQueries({ queryKey: ['employees'] })
  }
  return <>
    <header className="page-heading"><p className="eyebrow">Administration</p><h1>Employee accounts</h1><p className="muted">Provision individual accounts and manage access to the shared workspace.</p></header>
    {notice && <p className="notice" role="status">{notice}</p>}
    {action && <EmployeeAction key={action.kind === 'create' ? 'create' : `${action.employee.id}-${action.kind}`} action={action} onCancel={() => setAction(null)} onChanged={changed} />}
    <section className="panel">
      <div className="panel-heading"><div><h2>Employees</h2><p className="muted small">The administrator account is managed separately.</p></div><button type="button" className="primary" disabled={action !== null || employees.isError || employees.isPending} onClick={() => open({ kind: 'create' })}>Create employee</button></div>
      {employees.isPending && <p role="status">Loading employees…</p>}
      {employees.isError && <div><p role="alert" className="error">{errorMessage(employees.error)}</p><button className="secondary" type="button" onClick={() => void employees.refetch()}>Retry</button></div>}
      {!employees.isError && employees.data && <>
        {employees.data.items.length === 0 ? <p className="muted">No employee accounts on this page.</p> : <div className="table-scroll"><table><thead><tr><th scope="col">Employee</th><th scope="col">Access</th><th scope="col">Password</th><th scope="col">Last sign-in</th><th scope="col">Actions</th></tr></thead><tbody>
          {employees.data.items.map(employee => <tr key={employee.id}>
            <td><strong>{employee.display_name}</strong><div className="muted small">@{employee.username}</div></td>
            <td><span className={`status ${employee.is_active ? 'status-completed' : 'status-failed'}`}>{employee.is_active ? 'Active' : 'Disabled'}</span></td>
            <td>{employee.must_change_password ? 'Change required' : 'Set'}</td>
            <td>{employee.last_login_at ? new Date(employee.last_login_at).toLocaleString() : 'Never'}</td>
            <td><div className="actions"><button className="secondary" type="button" disabled={action !== null} aria-label={`Edit ${employee.username}`} onClick={() => open({ kind: 'rename', employee })}>Edit</button><button className="secondary" type="button" disabled={action !== null} aria-label={`Reset password for ${employee.username}`} onClick={() => open({ kind: 'reset', employee })}>Reset password</button><button className="secondary" type="button" disabled={action !== null} aria-label={`${employee.is_active ? 'Disable' : 'Enable'} ${employee.username}`} onClick={() => open({ kind: 'toggle', employee })}>{employee.is_active ? 'Disable' : 'Enable'}</button></div></td>
          </tr>)}
        </tbody></table></div>}
        <div className="actions"><button className="secondary" type="button" disabled={offset === 0 || employees.isFetching || action !== null} onClick={() => setOffset(value => Math.max(0, value - PAGE_SIZE))}>Previous</button><span className="muted small">Page {Math.floor(offset / PAGE_SIZE) + 1}</span><button className="secondary" type="button" disabled={!employees.data.has_more || employees.isFetching || action !== null} onClick={() => setOffset(value => value + PAGE_SIZE)}>Next</button></div>
      </>}
    </section>
  </>
}

function EmployeeAction({ action, onCancel, onChanged }: { action: Action; onCancel: () => void; onChanged: (message: string) => Promise<void> }) {
  const client = useQueryClient()
  const [username, setUsername] = useState('')
  const [name, setName] = useState(action.kind === 'rename' ? action.employee.display_name : '')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submitting = useRef(false)
  const needsPassword = action.kind === 'create' || action.kind === 'reset'
  const title = action.kind === 'create' ? 'Create employee' : action.kind === 'rename' ? 'Edit display name' : action.kind === 'reset' ? 'Reset employee password' : action.employee.is_active ? 'Disable employee' : 'Enable employee'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    setError('')
    if (needsPassword && (password !== confirmPassword || Array.from(password).length < 15 || new TextEncoder().encode(password).length > 1024)) {
      setError('Passwords must match, contain at least 15 characters and use at most 1024 UTF-8 bytes.')
      return
    }
    if ((action.kind === 'create' || action.kind === 'rename') && !name.trim()) { setError('Enter a display name.'); return }
    submitting.current = true
    setBusy(true)
    // Never keep credentials in a mutation cache or browser storage.
    setPassword(''); setConfirmPassword('')
    try {
      let message: string
      if (action.kind === 'create') {
        await api<Employee>(usersPath, { method: 'POST', body: { username: username.trim(), display_name: name.trim(), password } })
        message = 'Employee created. Share the temporary password securely; a password change is required at first sign-in.'
      } else if (action.kind === 'rename') {
        await api<Employee>(`${usersPath}/${action.employee.id}`, { method: 'PATCH', body: { display_name: name.trim() } })
        message = 'Display name updated.'
      } else if (action.kind === 'reset') {
        await api<void>(`${usersPath}/${action.employee.id}/reset-password`, { method: 'POST', body: { password } })
        message = 'Password reset. Existing sessions revoked; a password change is required at next sign-in.'
      } else {
        await api<Employee>(`${usersPath}/${action.employee.id}`, { method: 'PATCH', body: { is_active: !action.employee.is_active } })
        message = action.employee.is_active ? 'Employee disabled. Existing sessions revoked.' : 'Employee enabled.'
      }
      await onChanged(message)
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) void client.invalidateQueries({ queryKey: sessionKey })
      setError(action.kind === 'create' && e instanceof ApiError && e.status === 409 ? 'That username is already in use.' : errorMessage(e))
    } finally { submitting.current = false; setBusy(false) }
  }

  return <section className="panel feature-form" aria-labelledby="employee-action-title"><h2 id="employee-action-title">{title}</h2>
    {action.kind !== 'create' && <p className="muted">{action.employee.display_name} (@{action.employee.username})</p>}
    <form className="form-stack" onSubmit={submit}>
      {action.kind === 'create' && <label>Username<input required minLength={3} maxLength={64} pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]{2,63}" autoComplete="off" value={username} onChange={e => setUsername(e.target.value)} disabled={busy} /></label>}
      {(action.kind === 'create' || action.kind === 'rename') && <label>Display name<input required maxLength={100} value={name} onChange={e => setName(e.target.value)} disabled={busy} /></label>}
      {needsPassword && <><p className="muted small">Choose a unique temporary password of at least 15 characters. Share it using an approved secure channel, not email or chat. The employee must change it before using the workspace.</p><label>Temporary password<input type="password" autoComplete="new-password" required minLength={15} maxLength={1024} value={password} onChange={e => setPassword(e.target.value)} disabled={busy} /></label><label>Confirm temporary password<input type="password" autoComplete="new-password" required minLength={15} maxLength={1024} value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} disabled={busy} /></label></>}
      {action.kind === 'reset' && <p className="notice">Resetting this password revokes the employee’s existing sessions.</p>}
      {action.kind === 'toggle' && <p className="notice">{action.employee.is_active ? 'Confirm disabling this account. Existing sessions will be revoked and new sign-ins blocked. An already running extraction may finish.' : 'Confirm enabling this account. The employee will need to sign in again.'}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions"><button className="primary" disabled={busy}>{busy ? 'Saving…' : action.kind === 'toggle' ? `Confirm ${action.employee.is_active ? 'disable' : 'enable'}` : title}</button><button type="button" className="secondary" disabled={busy} onClick={onCancel}>Cancel</button></div>
    </form>
  </section>
}
