// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import JobDetail from './JobDetail'
import type { Job, User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const id = '11111111-1111-4111-8111-111111111111'
const base: Job = {
  id, query_id: '22222222-2222-4222-8222-222222222222', country_code: null, city: null, query: null,
  discovery_type: 'website_directory', directory_url: 'https://example.org/members', max_results: 100,
  status: 'failed', created_at: '2026-12-11T08:00:00Z', started_at: null, completed_at: null,
  duration_seconds: 2, reported_credits: null, unknown_credit_responses: null, result_count: 0, failure_count: 1,
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function show(job: Job) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(job), { status: 200, headers: { 'Content-Type': 'application/json' } })))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[`/jobs/${id}`]}><Routes><Route path="/jobs/:jobId" element={<JobDetail user={user} />} /></Routes></MemoryRouter></QueryClientProvider>)
}

it('explains a known directory rejection without replacing the failed status', async () => {
  show({ ...base, directory_diagnostics: { failure_code: 'access_denied', failure_message: 'The source website denied access. Try another permitted directory.' } })
  expect((await screen.findByRole('alert')).textContent).toContain('denied access')
  expect(screen.getByText('failed')).toBeTruthy()
})

it('retains the generic failure message for historical jobs', async () => {
  show(base)
  expect((await screen.findByRole('alert')).textContent).toContain('Review the job with your administrator')
})

it('labels country-only searches without an empty city', async () => {
  show({ ...base, discovery_type: 'business_search', country_code: 'AM', city: '', query: 'Outbound trekking companies' })
  expect(await screen.findByText(/Country-wide · AM/)).toBeTruthy()
})

it('shows discovery and incomplete enrichment independently for partial jobs', async () => {
  show({ ...base, status: 'partial', result_count: 100, failure_count: 0,
    directory_diagnostics: { total_discovered: 100, total_processed: 100, incomplete_contacts: 17, warning_count: 2, businesses_with_phone: 65 },
  })
  const summary = await screen.findByRole('region', { name: 'Directory diagnostics' })
  expect(within(summary).getByText('Incomplete contact extraction')).toBeTruthy()
  expect(within(summary).getByText('17')).toBeTruthy()
  expect(within(summary).getByText('65')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Export stored leads' })).toBeTruthy()
})
