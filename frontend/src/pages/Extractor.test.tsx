// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Extractor from './Extractor'
import type { User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const jobId = 'c24751bb-fb45-4d39-a07a-5d12eaa4d547'
const response = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

async function prepare(active: boolean, exists = true, submit = true) {
  const submissions: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    if (path === '/api/v1/countries') return response([{ code: 'NP', name: 'Nepal' }, { code: 'GB', name: 'United Kingdom' }])
    if (path === '/api/v1/cities?country_code=NP') return response(['Kathmandu', 'Pokhara'])
    if (path === '/api/v1/cities?country_code=GB') return response(['London'])
    if (path === '/api/v1/searches/check') return response({ exists, active_job: active, refetch_allowed: exists && !active, latest_job: exists ? { id: jobId } : null })
    if (path === '/api/v1/jobs') { submissions.push(JSON.parse(String(options.body))); return response({ id: jobId }) }
    throw new Error(`Unexpected test request: ${path}`)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><MemoryRouter><Routes><Route path="/" element={<Extractor user={user} />} /><Route path="/jobs/:jobId" element={<p>Job accepted</p>} /></Routes></MemoryRouter></QueryClientProvider>)
  const actor = userEvent.setup()
  await waitFor(() => expect((screen.getByLabelText('Country') as HTMLInputElement).matches(':disabled')).toBe(false))
  await actor.type(screen.getByLabelText('Country'), 'Nep')
  await actor.click(await screen.findByRole('option', { name: 'Nepal (NP)' }))
  await actor.type(screen.getByLabelText('City'), 'Kathmandu')
  const search = screen.getByLabelText('Business search') as HTMLInputElement
  expect(search.value).toBe('')
  expect(search.autocomplete).toBe('off')
  const maximum = screen.getByLabelText('Maximum results') as HTMLInputElement
  expect(maximum.value).toBe('100')
  expect(maximum.readOnly).toBe(true)
  expect(maximum.disabled).toBe(true)
  await actor.type(search, 'Travel agencies')
  if (submit) await actor.click(screen.getByRole('button', { name: 'Check and queue extraction' }))
  return { actor, submissions }
}

describe('duplicate search flow', () => {
  it('requires confirmation before a paid re-fetch', async () => {
    const { actor, submissions } = await prepare(false)
    const button = await screen.findByRole('button', { name: 'Confirm paid re-fetch' })
    expect(submissions).toHaveLength(0)
    await actor.click(button)
    await screen.findByText('Job accepted')
    expect(submissions).toEqual([{ country_code: 'NP', city: 'Kathmandu', query: 'Travel agencies', max_results: 100, refetch: true }])
  })
  it('blocks re-fetch when a job is active', async () => {
    const { submissions } = await prepare(true)
    await screen.findByText('Search already running or queued')
    expect(screen.queryByRole('button', { name: 'Confirm paid re-fetch' })).toBeNull()
    expect(submissions).toHaveLength(0)
  })
  it('queues a new search with refetch false', async () => {
    const { submissions } = await prepare(false, false)
    await screen.findByText('Job accepted')
    await waitFor(() => expect(submissions).toEqual([{ country_code: 'NP', city: 'Kathmandu', query: 'Travel agencies', max_results: 100, refetch: false }]))
  })
})


describe('searchable locations', () => {
  it('filters city suggestions and resets the city when country changes', async () => {
    const { actor, submissions } = await prepare(false, false, false)
    const city = screen.getByLabelText('City') as HTMLInputElement
    await actor.clear(city)
    await actor.type(city, 'Pok')
    await actor.click(await screen.findByRole('option', { name: 'Pokhara' }))
    expect(city.value).toBe('Pokhara')
    const country = screen.getByLabelText('Country')
    await actor.clear(country)
    await actor.type(country, 'GB')
    await actor.keyboard('{ArrowDown}{Enter}')
    const newCity = screen.getByLabelText('City') as HTMLInputElement
    expect(newCity.value).toBe('')
    await actor.type(newCity, 'Lon')
    await actor.click(await screen.findByRole('option', { name: 'London' }))
    expect(newCity.value).toBe('London')
    expect(submissions).toHaveLength(0)
  })
  it('allows a custom city and submits the ISO country code', async () => {
    const { actor, submissions } = await prepare(false, false, false)
    const city = screen.getByLabelText('City')
    await actor.clear(city)
    await actor.type(city, 'Custom town')
    await actor.click(screen.getByRole('button', { name: 'Check and queue extraction' }))
    await screen.findByText('Job accepted')
    expect(submissions).toEqual([{ country_code: 'NP', city: 'Custom town', query: 'Travel agencies', max_results: 100, refetch: false }])
  })
})


it('shows a loader while city suggestions are pending and removes it when loaded', async () => {
  let resolveCities: (value: Response) => void = () => { throw new Error('City request not started') }
  const cityResponse = new Promise<Response>(resolve => { resolveCities = resolve })
  const fetchMock = vi.fn(async (path: string) => {
    if (path === '/api/v1/countries') return response([{ code: 'NP', name: 'Nepal' }])
    if (path === '/api/v1/cities?country_code=NP') return cityResponse
    throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><MemoryRouter><Extractor user={user} /></MemoryRouter></QueryClientProvider>)
  const actor = userEvent.setup()
  const country = screen.getByLabelText('Country') as HTMLInputElement
  await waitFor(() => expect(country.matches(':disabled')).toBe(false))
  await actor.type(country, 'Nep')
  await actor.click(await screen.findByRole('option', { name: 'Nepal (NP)' }))
  await screen.findByText('Loading city suggestions…')
  expect((screen.getByLabelText('City') as HTMLInputElement).matches(':disabled')).toBe(false)
  resolveCities(response(['Kathmandu']))
  await waitFor(() => expect(screen.queryByText('Loading city suggestions…')).toBeNull())
  await actor.type(screen.getByLabelText('City'), 'Kath')
  await screen.findByRole('option', { name: 'Kathmandu' })
})
