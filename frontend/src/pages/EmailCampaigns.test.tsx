// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import EmailCampaigns from './EmailCampaigns'

const now = '2026-12-27T12:00:00Z'
const campaign = {
  id: 'campaign-1',
  name: 'Partner outreach',
  status: 'draft',
  recipient_count: 0,
  lawful_basis_confirmed: false,
  created_at: now,
  updated_at: now,
  subject_template: null,
  body_text_template: null,
}
const response = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('creates draft campaigns while clearly keeping outbound delivery disabled', async () => {
  const requests: { path: string; method: string }[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    requests.push({ path, method })
    if (path === '/api/v1/email-campaigns?limit=100') {
      return response({ items: [], limit: 100, offset: 0, has_more: false })
    }
    if (path === '/api/v1/email-campaigns' && method === 'POST') return response(campaign, 201)
    if (path === '/api/v1/email-campaigns/campaign-1') return response(campaign)
    if (path === '/api/v1/email-campaigns/campaign-1/recipients?limit=100') {
      return response({ items: [], limit: 100, offset: 0, has_more: false })
    }
    if (path === '/api/v1/email-templates') return response({ items: [] })
    if (path === '/api/v1/businesses?limit=100&offset=0') {
      return response({ items: [], limit: 100, offset: 0, has_more: false })
    }
    throw new Error(`Unexpected request: ${path}`)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><EmailCampaigns /></QueryClientProvider>)
  const actor = userEvent.setup()

  expect(await screen.findByRole('heading', { name: 'Outbound delivery is disabled' })).toBeTruthy()
  await actor.type(screen.getByRole('textbox', { name: 'New campaign name' }), campaign.name)
  await actor.click(screen.getByRole('button', { name: 'Create draft' }))
  expect(await screen.findByRole('heading', { name: 'Partner outreach' })).toBeTruthy()
  await waitFor(() => expect(requests.some(item => item.path === '/api/v1/email-campaigns' && item.method === 'POST')).toBe(true))
  expect(requests.some(item => item.path.endsWith('/launch'))).toBe(false)
  expect(screen.getByRole('button', { name: 'Sending is disabled' }).hasAttribute('disabled')).toBe(true)
}, 15_000)
