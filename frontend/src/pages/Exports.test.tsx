// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Exports from './Exports'
import type { User } from '../api/types'

const user: User = { id: 'test-user', username: 'tester', display_name: 'Tester', role: 'employee', must_change_password: false }
const response = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('searches countries, loads stored cities and clears selection on country change', async () => {
  const requests: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    requests.push(path)
    if (path === '/api/v1/countries') return response([{ code: 'NP', name: 'Nepal' }, { code: 'GB', name: 'United Kingdom' }])
    if (path.startsWith('/api/v1/locations?')) {
      const code = new URLSearchParams(path.split('?')[1]).get('country_code')
      if (code === 'NP' || code === 'GB') return response({ items: [{ country_code: code, city: code === 'NP' ? 'Kathmandu' : 'London', business_count: 5 }], limit: 100, offset: 0, has_more: false })
    }
    throw new Error(`Unexpected request: ${path}`)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><Exports user={user} /></QueryClientProvider>)
  const actor = userEvent.setup()
  const country = screen.getByRole('combobox', { name: 'Country' }) as HTMLInputElement
  await waitFor(() => expect(country.disabled).toBe(false))
  await actor.type(country, 'Nep')
  await actor.click(await screen.findByRole('option', { name: 'Nepal (NP)' }))
  await actor.selectOptions(screen.getByLabelText('Export scope'), 'city')
  await screen.findByRole('option', { name: 'Kathmandu (5 businesses)' })
  await actor.selectOptions(screen.getByLabelText('City'), 'Kathmandu')
  const download = screen.getByRole('button', { name: 'Download Excel' }) as HTMLButtonElement
  expect(download.disabled).toBe(false)
  await actor.clear(country)
  expect(download.disabled).toBe(true)
  await actor.type(country, 'GB')
  await actor.click(await screen.findByRole('option', { name: 'United Kingdom (GB)' }))
  await screen.findByRole('option', { name: 'London (5 businesses)' })
  expect((screen.getByLabelText('City') as HTMLSelectElement).value).toBe('')
  expect(download.disabled).toBe(true)
  expect(requests.filter(path => path.startsWith('/api/v1/locations?')).every(path => /country_code=(NP|GB)&/.test(path))).toBe(true)
})
