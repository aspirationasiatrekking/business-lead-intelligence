import { useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError, errorMessage } from '../api/client'
import { sessionKey } from '../auth/session'

export default function ChangePassword({ required, onLogout }: { required: boolean; onLogout: () => Promise<void> }) {
  const client = useQueryClient()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    if (next !== confirm || next.length < 15 || new TextEncoder().encode(next).length > 1024 || current === next) {
      setError('Use a different password of at least 15 characters, within 1024 UTF-8 bytes. Confirmation must match.')
      return
    }
    setBusy(true)
    setError('')
    try {
      await client.cancelQueries()
      await api<void>('/api/v1/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next } })
      await client.cancelQueries()
      client.removeQueries({ predicate: q => q.queryKey[0] !== 'session' })
      client.setQueryData(sessionKey, null)
    } catch (e) {
      setError(errorMessage(e))
      if (e instanceof ApiError && e.status === 401) void client.invalidateQueries({ queryKey: sessionKey })
    } finally {
      setCurrent(''); setNext(''); setConfirm(''); setBusy(false)
    }
  }

  return <section className="auth-card password-card"><h2>{required ? 'Set a new password' : 'Change password'}</h2><p className="muted">Choose a password with at least 15 characters. You will need to sign in again.</p>
    <form className="form-stack" onSubmit={submit}>
      <label>Current password<input type="password" autoComplete="current-password" required maxLength={1024} value={current} onChange={e => setCurrent(e.target.value)} disabled={busy} /></label>
      <label>New password<input type="password" autoComplete="new-password" required minLength={15} maxLength={1024} value={next} onChange={e => setNext(e.target.value)} disabled={busy} /></label>
      <label>Confirm new password<input type="password" autoComplete="new-password" required minLength={15} maxLength={1024} value={confirm} onChange={e => setConfirm(e.target.value)} disabled={busy} /></label>
      {error && <p role="alert" className="error">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? 'Saving…' : 'Save password'}</button>
      {required && <button type="button" className="secondary" disabled={busy} onClick={() => { setBusy(true); void onLogout().catch(e => setError(errorMessage(e))).finally(() => setBusy(false)) }}>Sign out</button>}
    </form>
  </section>
}
