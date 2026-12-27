import { Navigate, Route, Routes } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from './api/client'
import { sessionKey, useSession } from './auth/session'
import Layout from './components/Layout'
import Login from './pages/Login'
import ChangePassword from './pages/ChangePassword'
import Dashboard from './pages/Dashboard'
import Extractor from './pages/Extractor'
import JobHistory from './pages/JobHistory'
import JobDetail from './pages/JobDetail'
import Exports from './pages/Exports'
import Employees from './pages/Employees'
import LeadGroups from './pages/LeadGroups'
import EmailCampaigns from './pages/EmailCampaigns'

export default function App() {
  const client = useQueryClient()
  const session = useSession()

  async function logout() {
    await client.cancelQueries()
    await api<void>('/api/v1/auth/logout', { method: 'POST' })
    await client.cancelQueries()
    client.removeQueries({ predicate: q => q.queryKey[0] !== 'session' })
    client.setQueryData(sessionKey, null)
  }

  if (session.isPending) return <main className="centered" role="status">Checking your session…</main>
  if (session.isError) return <main className="centered"><section className="panel"><h1>Unable to verify session</h1><p role="alert" className="error">{errorMessage(session.error)}</p><button className="primary" onClick={() => void session.refetch()}>Retry</button></section></main>
  const user = session.data
  if (!user) return <Login />
  if (user.must_change_password) return <main className="centered"><ChangePassword key={user.id} required onLogout={logout} /></main>
  return <Routes>
    <Route element={<Layout key={user.id} user={user} onLogout={logout} />}>
      <Route index element={<Dashboard user={user} />} />
      <Route path="extract" element={<Extractor user={user} />} />
      <Route path="jobs" element={<JobHistory user={user} />} />
      <Route path="jobs/:jobId" element={<JobDetail user={user} />} />
      <Route path="exports" element={<Exports user={user} />} />
      <Route path="groups" element={<LeadGroups />} />
      <Route path="campaigns" element={<EmailCampaigns />} />
      <Route path="employees" element={<Employees user={user} />} />
      <Route path="password" element={<ChangePassword required={false} onLogout={logout} />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Route>
  </Routes>
}
