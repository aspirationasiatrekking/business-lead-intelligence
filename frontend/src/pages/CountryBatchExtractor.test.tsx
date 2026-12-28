// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CountryBatchExtractor from './CountryBatchExtractor'
import type { Job, User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const jobId = 'c24751bb-fb45-4d39-a07a-5d12eaa4d547'
const queryId = '5f338173-7ba8-4e50-bbae-dfeaff9e59c3'
const queued: Job = {
  id: jobId, query_id: queryId, country_code: 'AM', city: '', query: 'outbound trekking and tour companies',
  discovery_type: 'business_search', directory_url: null, max_results: 100, status: 'queued',
  created_at: '2026-12-28T08:00:00Z', started_at: null, completed_at: null, duration_seconds: null,
  reported_credits: null, unknown_credit_responses: null, result_count: 0, failure_count: 0,
}
const completed: Job = { ...queued, status: 'completed', result_count: 2, completed_at: '2026-12-28T08:02:00Z' }
const response = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('confirms and queues a selected country batch, then shows updated job status', async () => {
  const submissions: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    if (path === '/api/v1/jobs/batch') {
      submissions.push(JSON.parse(String(options.body)))
      return response({ items: [{ country_code: 'AM', country_name: 'Armenia', outcome: 'queued', message: null, job: queued }] })
    }
    if (path === '/api/v1/jobs?limit=100') {
      return response({ items: [completed], limit: 100, offset: 0, has_more: false })
    }
    throw new Error(`Unexpected test request: ${path}`)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><MemoryRouter><CountryBatchExtractor user={user} /></MemoryRouter></QueryClientProvider>)
  const actor = userEvent.setup()

  expect(screen.getAllByRole('checkbox')).toHaveLength(46)
  expect((screen.getByLabelText('Maximum results per country') as HTMLInputElement).value).toBe('100')
  await actor.click(screen.getByRole('button', { name: 'Clear' }))
  await actor.click(screen.getByLabelText('Armenia (AM)'))
  await actor.click(screen.getByRole('button', { name: 'Review batch' }))
  expect(screen.getByRole('group', { name: 'Batch confirmation' })).toBeTruthy()
  expect(screen.getByText(/up to 100 results total/)).toBeTruthy()
  expect(submissions).toHaveLength(0)

  await actor.click(screen.getByRole('button', { name: 'Confirm and queue 1 searches' }))
  await waitFor(() => expect(submissions).toEqual([{
    country_codes: ['AM'],
    query: 'outbound trekking and tour companies',
    max_results: 100,
  }]))
  expect(await screen.findByText('completed')).toBeTruthy()
  expect(screen.getByText('2', { selector: 'td' })).toBeTruthy()
})
