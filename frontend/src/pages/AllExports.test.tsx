// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import AllExports from './AllExports'
import type { User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const groupId = 'c4b95a9c-91b5-48a5-b80c-73ef93ed5149'
const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('counts and downloads with combined country, group, contact and score filters', async () => {
  const paths: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    paths.push(path)
    if (path === '/api/v1/countries') return json([{ code: 'DE', name: 'Germany' }, { code: 'FR', name: 'France' }])
    if (path.startsWith('/api/v1/lead-groups?')) return json({ items: [{ id: groupId, name: 'Partners' }], limit: 100, offset: 0, has_more: false })
    if (path.startsWith('/api/v1/exports/all/count?')) return json({ record_count: 7 })
    if (path.startsWith('/api/v1/exports/all?')) {
      return new Response('workbook', { headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'X-Export-Row-Count': '7' } })
    }
    throw new Error(`Unexpected request: ${path}`)
  }))
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><AllExports user={user} /></QueryClientProvider>)
  const actor = userEvent.setup()
  await waitFor(() => expect(paths.length).toBeGreaterThan(0))
  await waitFor(() => expect((screen.getByLabelText('Actual business countries') as HTMLSelectElement).disabled).toBe(false))
  await actor.selectOptions(screen.getByLabelText('Actual business countries'), 'DE')
  await actor.selectOptions(screen.getByLabelText('Requested search countries'), 'FR')
  await actor.selectOptions(screen.getByLabelText('Custom lead groups'), groupId)
  await actor.selectOptions(screen.getByLabelText('Has email'), 'true')
  await actor.type(screen.getByLabelText('Lead score minimum'), '80')
  await actor.click(screen.getByRole('button', { name: 'Count matching businesses' }))
  await screen.findByText('7 matching businesses.')

  const countPath = paths.find(path => path.startsWith('/api/v1/exports/all/count?')) ?? ''
  const countParams = new URLSearchParams(countPath.split('?')[1])
  expect(countParams.get('actual_country_code')).toBe('DE')
  expect(countParams.get('requested_country_code')).toBe('FR')
  expect(countParams.get('lead_group_id')).toBe(groupId)
  expect(countParams.get('has_email')).toBe('true')
  expect(countParams.get('lead_score_min')).toBe('80')

  vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() }))
  await actor.click(screen.getByRole('button', { name: 'Download Excel' }))
  await waitFor(() => expect(paths.some(path => path.startsWith('/api/v1/exports/all?'))).toBe(true))
  expect(await screen.findByText('Exported 7 businesses.')).toBeTruthy()
}, 15000)
