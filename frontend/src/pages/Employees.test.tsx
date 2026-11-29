// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Employees from './Employees'
import type { Employee, User } from '../api/types'

const admin: User = { id: 'admin', username: 'admin', display_name: 'Admin', role: 'admin', must_change_password: false }
const employee: Employee = { id: 'employee-id', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false, is_active: true, created_at: '2026-11-29T00:00:00Z', last_login_at: null }
const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200 })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function prepare(user = admin) {
  const writes: { path: string; method: string; body: unknown; csrf: string | null }[] = []
  const fetcher = vi.fn(async (path: string, options: RequestInit) => {
    if (options.method === 'GET') return json({ items: [employee], limit: 20, offset: 0, has_more: false })
    writes.push({ path, method: String(options.method), body: JSON.parse(String(options.body)), csrf: new Headers(options.headers).get('X-BLI-CSRF') })
    return path.endsWith('/reset-password') ? new Response(null, { status: 204 }) : json(employee)
  })
  vi.stubGlobal('fetch', fetcher)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><Employees user={user} /></QueryClientProvider>)
  return { actor: userEvent.setup(), writes, fetcher }
}

describe('employee administration', () => {
  it('does not request employee records for an employee', () => {
    const { fetcher } = prepare(employee)
    expect(screen.getByText('Access denied')).toBeTruthy()
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('creates an employee without accepting a role field', async () => {
    const { actor, writes } = prepare()
    await screen.findByText('Tester')
    await actor.click(screen.getByRole('button', { name: 'Create employee' }))
    await actor.type(screen.getByLabelText('Username'), 'newtester')
    await actor.type(screen.getByLabelText('Display name'), 'New Tester')
    await actor.type(screen.getByLabelText('Temporary password', { exact: true }), 'test-only-password-123')
    await actor.type(screen.getByLabelText('Confirm temporary password'), 'test-only-password-123')
    const buttons = screen.getAllByRole('button', { name: 'Create employee' })
    await actor.click(buttons[0])
    await screen.findByText(/Employee created/)
    expect(writes).toEqual([{ path: '/api/v1/admin/users', method: 'POST', body: { username: 'newtester', display_name: 'New Tester', password: 'test-only-password-123' }, csrf: '1' }])
  })
  it('requires explicit confirmation before disabling an account', async () => {
    const { actor, writes } = prepare()
    await actor.click(await screen.findByRole('button', { name: 'Disable tester' }))
    expect(writes).toHaveLength(0)
    await actor.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(writes).toHaveLength(0)
    await actor.click(screen.getByRole('button', { name: 'Disable tester' }))
    await actor.click(screen.getByRole('button', { name: 'Confirm disable' }))
    await screen.findByText(/Employee disabled/)
    expect(writes).toEqual([{ path: '/api/v1/admin/users/employee-id', method: 'PATCH', body: { is_active: false }, csrf: '1' }])
  })
  it('rejects mismatched temporary passwords without a reset request', async () => {
    const { actor, writes } = prepare()
    await actor.click(await screen.findByRole('button', { name: 'Reset password for tester' }))
    await actor.type(screen.getByLabelText('Temporary password', { exact: true }), 'test-only-password-123')
    await actor.type(screen.getByLabelText('Confirm temporary password'), 'different-password-123')
    await actor.click(screen.getByRole('button', { name: 'Reset employee password' }))
    await screen.findByRole('alert')
    expect(writes).toHaveLength(0)
  })
  it('sends only a temporary password to the reset endpoint', async () => {
    const { actor, writes } = prepare()
    await actor.click(await screen.findByRole('button', { name: 'Reset password for tester' }))
    await actor.type(screen.getByLabelText('Temporary password', { exact: true }), 'test-only-password-123')
    await actor.type(screen.getByLabelText('Confirm temporary password'), 'test-only-password-123')
    await actor.click(screen.getByRole('button', { name: 'Reset employee password' }))
    await screen.findByText(/Password reset/)
    expect(writes).toEqual([{ path: '/api/v1/admin/users/employee-id/reset-password', method: 'POST', body: { password: 'test-only-password-123' }, csrf: '1' }])
  })
})
