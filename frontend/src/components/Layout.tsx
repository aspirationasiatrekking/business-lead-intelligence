import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { LayoutDashboard, LockKeyhole, LogOut, Search, History, Download, Users, FolderKanban, Mail } from 'lucide-react'
import type { User } from '../api/types'
import { errorMessage } from '../api/client'

export default function Layout({ user, onLogout }: { user: User; onLogout: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function logout() {
    setBusy(true); setError('')
    try { await onLogout() } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  return <div className="shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">BLI</span><div><strong>Lead Intelligence</strong><span>Company workspace</span></div></div>
      <nav aria-label="Main navigation"><p className="nav-label">Workspace</p><NavLink to="/" end><LayoutDashboard size={18} aria-hidden="true" /> Overview</NavLink><NavLink to="/extract"><Search size={18} aria-hidden="true" /> Extract leads</NavLink><NavLink to="/jobs"><History size={18} aria-hidden="true" /> Job history</NavLink><NavLink to="/exports"><Download size={18} aria-hidden="true" /> Export center</NavLink><NavLink to="/groups"><FolderKanban size={18} aria-hidden="true" /> Lead groups</NavLink><NavLink to="/campaigns"><Mail size={18} aria-hidden="true" /> Email campaigns</NavLink>{user.role === 'admin' && <NavLink to="/employees"><Users size={18} aria-hidden="true" /> Employees</NavLink>}<NavLink to="/password"><LockKeyhole size={18} aria-hidden="true" /> Change password</NavLink></nav>
      <div className="sidebar-account"><strong>{user.display_name}</strong><span>{user.role === 'admin' ? 'Administrator' : 'Employee'}</span><button type="button" className="signout" onClick={() => void logout()} disabled={busy}><LogOut size={17} aria-hidden="true" />{busy ? 'Signing out…' : 'Sign out'}</button>{error && <p role="alert" className="sidebar-error">{error}</p>}</div>
    </aside>
    <main className="workspace"><Outlet /></main>
  </div>
}
