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
  sender_name: null,
  sender_email: null,
  reply_to_email: null,
  created_at: now,
  updated_at: now,
  subject_template: null,
  body_text_template: null,
  status_counts: {},
}
const config = {
  sending_enabled: false,
  default_sender_email: 'sales@company.example',
  default_sender_name: 'Aspiration Asia',
  allowed_senders: [],
  max_batch_size: 250,
  placeholders: [
    'business_name',
    'contact_person',
    'city',
    'country',
    'location',
    'website',
    'email',
    'address',
    'category',
    'phone',
  ],
}
const response = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('creates campaigns, omits stored businesses table, and supports manual add and placeholders', async () => {
  const requests: { path: string; method: string; body?: string }[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    requests.push({ path, method, body: typeof init?.body === 'string' ? init.body : undefined })
    if (path === '/api/v1/email-campaigns/config') return response(config)
    if (path === '/api/v1/email-campaigns?limit=100') {
      return response({ items: [], limit: 100, offset: 0, has_more: false })
    }
    if (path === '/api/v1/email-campaigns' && method === 'POST') return response(campaign, 201)
    if (path === '/api/v1/email-campaigns/campaign-1') return response(campaign)
    if (path === '/api/v1/email-campaigns/campaign-1/recipients?limit=100') {
      return response({ items: [], limit: 100, offset: 0, has_more: false })
    }
    if (path === '/api/v1/email-campaigns/campaign-1/recipients' && method === 'POST') {
      return response({ added: 2, suppressed: 0, skipped_duplicates: 0, invalid_emails: [] }, 201)
    }
    if (path === '/api/v1/email-campaigns/campaign-1/sender' && method === 'PATCH') {
      return response({ ...campaign, sender_email: 'outreach@company.example' })
    }
    if (path === '/api/v1/email-templates') return response({ items: [] })
    throw new Error(`Unexpected request: ${path}`)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<QueryClientProvider client={client}><EmailCampaigns /></QueryClientProvider>)
  const actor = userEvent.setup()

  expect(await screen.findByRole('heading', { name: 'Outbound delivery is disabled' })).toBeTruthy()
  await actor.type(screen.getByRole('textbox', { name: 'New campaign name' }), campaign.name)
  await actor.click(screen.getByRole('button', { name: 'Create campaign' }))
  expect(await screen.findByRole('heading', { name: 'Partner outreach' })).toBeTruthy()

  // Stored businesses table is completely removed.
  expect(screen.queryByText(/Add recipients from stored businesses/i)).toBeNull()
  expect(requests.some(item => item.path.startsWith('/api/v1/businesses'))).toBe(false)

  // Save sender email.
  const senderInput = screen.getByRole('textbox', { name: 'Sender email' })
  await actor.clear(senderInput)
  await actor.type(senderInput, 'outreach@company.example')
  await actor.click(screen.getByRole('button', { name: 'Save sender' }))
  await waitFor(() =>
    expect(requests.some(item => item.path.endsWith('/sender') && item.method === 'PATCH')).toBe(true),
  )

  // Switch to manual email tab and add multiple emails.
  await actor.click(screen.getByRole('tab', { name: 'Add email manually' }))
  await actor.type(
    screen.getByRole('textbox', { name: 'Email address(es)' }),
    'one@biz.example; two@biz.example',
  )
  await actor.click(screen.getByRole('button', { name: 'Add email' }))
  await waitFor(() =>
    expect(
      requests.some(
        item => item.path === '/api/v1/email-campaigns/campaign-1/recipients' && item.method === 'POST',
      ),
    ).toBe(true),
  )

  // Placeholder chip inserts into message body.
  await actor.click(screen.getByRole('button', { name: '{business_name}' }))
  expect((screen.getByRole('textbox', { name: 'Plain-text body' }) as HTMLTextAreaElement).value).toContain(
    '{business_name}',
  )
  expect(screen.getByRole('button', { name: 'Sending is disabled' }).hasAttribute('disabled')).toBe(true)
}, 15_000)
