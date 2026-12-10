// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import FilteredExports from './FilteredExports'
import type { User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const directory = 'https://www.example.com/country/uk?stateCode=GB&categoryCode=02'
const second = 'https://www.example.com/country/us'
const data = [{ directory_url: directory, business_count: 18 }, { directory_url: second, business_count: 10 }, { directory_url: 'https://empty.example.com/', business_count: 0 }]

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

function mount(groups = data) {
  const fetcher = vi.fn(async (path: string) => {
    if (path === '/api/v1/directories') return new Response(JSON.stringify(groups), { headers: { 'Content-Type': 'application/json' } })
    if (path.startsWith('/api/v1/filtered-exports?')) return new Response('Name\nExample', { headers: { 'Content-Type': 'text/csv' } })
    throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch', fetcher)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><FilteredExports user={user} mode="directory" /></QueryClientProvider>)
  return fetcher
}

it('searches sources and clears selection when the filter changes', async () => {
  mount()
  const actor = userEvent.setup()
  await actor.click(await screen.findByRole('radio', { name: /country\/uk/ }))
  expect(screen.getByText(directory)).toBeTruthy()
  expect((screen.getByRole('button', { name: 'Download Excel' }) as HTMLButtonElement).disabled).toBe(false)
  await actor.type(screen.getByRole('searchbox', { name: 'Search directories' }), 'country/us')
  expect(screen.queryByRole('radio', { name: /country\/uk/ })).toBeNull()
  expect(screen.getByRole('radio', { name: /country\/us/ })).toBeTruthy()
  expect((screen.getByRole('button', { name: 'Download Excel' }) as HTMLButtonElement).disabled).toBe(true)
  expect(screen.queryByText('empty.example.com')).toBeNull()
})

it('downloads the exact selected source URL including its query parameters', async () => {
  const fetcher = mount()
  const actor = userEvent.setup()
  await actor.click(await screen.findByRole('radio', { name: /country\/uk/ }))
  vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() }))
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  await actor.click(screen.getByRole('button', { name: 'Download CSV' }))
  await waitFor(() => expect(fetcher.mock.calls.some(([path]) => path.startsWith('/api/v1/filtered-exports?'))).toBe(true))
  const path = fetcher.mock.calls.find(([value]) => value.startsWith('/api/v1/filtered-exports?'))?.[0] ?? ''
  const params = new URLSearchParams(path.split('?')[1])
  expect(params.get('directory_url')).toBe(directory)
  expect(params.get('format')).toBe('csv')
})

it('paginates without merging separate directories and resets the page when searching', async () => {
  mount(Array.from({ length: 12 }, (_, i) => ({ directory_url: `https://example.com/list/${String(i).padStart(2, '0')}`, business_count: 1 })))
  const actor = userEvent.setup()
  await screen.findByRole('radio', { name: /list\/00/ })
  expect(screen.getAllByRole('radio')).toHaveLength(8)
  await actor.click(screen.getByRole('button', { name: 'More directories' }))
  expect(screen.getAllByRole('radio')).toHaveLength(4)
  await actor.type(screen.getByRole('searchbox', { name: 'Search directories' }), 'list/00')
  expect(screen.getAllByRole('radio')).toHaveLength(1)
  expect(screen.getByRole('radio', { name: /list\/00/ })).toBeTruthy()
})
