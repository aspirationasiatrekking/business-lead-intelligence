import { useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../api/client'
import type { User } from '../api/types'
import { sessionKey } from '../auth/session'

export default function Login() {
  const client = useQueryClient()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await client.cancelQueries()
      await api<User>('/api/v1/auth/login', { method: 'POST', body: { username, password } })
      client.removeQueries({ predicate: q => q.queryKey[0] !== 'session' })
      // Confirm the browser actually accepted the server cookie.
      const user = await api<User>('/api/v1/auth/me')
      await client.cancelQueries({ queryKey: sessionKey })
      client.setQueryData(sessionKey, user)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setPassword('')
      setBusy(false)
    }
  }

  return <main className="auth-layout">
    <section className="auth-intro"><span className="brand-mark">BLI</span><p className="eyebrow">Internal workspace</p><h1>Discover better business opportunities.</h1><p>Search, qualify and organize business leads in one secure workspace.</p></section>
    <section className="auth-card"><p className="eyebrow">Business Lead Intelligence</p><h2>Sign in</h2><p className="muted">Use your company account to continue.</p>
      <form onSubmit={submit} className="form-stack">
        <label>Username<input autoComplete="username" required maxLength={128} value={username} onChange={e => setUsername(e.target.value)} disabled={busy} /></label>
        <label>Password<input type="password" autoComplete="current-password" required maxLength={1024} value={password} onChange={e => setPassword(e.target.value)} disabled={busy} /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form><p className="muted small">Accounts are provisioned by your administrator.</p>
    </section>
  </main>
}
