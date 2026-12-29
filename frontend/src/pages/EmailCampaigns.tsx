import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  api,
  campaignApi,
  errorMessage,
  uploadCampaignImport,
} from '../api/client'
import type {
  CampaignImportPreview,
  CampaignImportResult,
  CampaignLaunchResult,
  EmailCampaign,
  EmailCampaignConfig,
  ManualRecipientResult,
  RetryFailedResult,
  TestSendResult,
} from '../api/client'

type CampaignPage = { items: EmailCampaign[]; has_more: boolean }
type Recipient = {
  id: string
  business_name: string
  email: string
  country: string | null
  city: string | null
  website?: string | null
  contact_person?: string | null
  address?: string | null
  category?: string | null
  phone?: string | null
  status: string
  last_error_code?: string | null
  rendered_subject: string | null
  rendered_body_text: string | null
}
type RecipientPage = { items: Recipient[]; has_more: boolean }
type Template = { id: string; name: string; subject_template: string; body_text_template: string }
type TemplatePage = { items: Template[] }

const DEFAULT_PLACEHOLDERS = [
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
]

function renderPreviewText(template: string, values: Record<string, string>): string {
  return template.replace(/\{([a-z_]+)\}/g, (match, key: string) => {
    return key in values ? values[key] : match
  })
}

export default function EmailCampaigns() {
  const client = useQueryClient()
  const [selectedId, setSelectedId] = useState('')
  const [name, setName] = useState('')
  const [initialSenderEmail, setInitialSenderEmail] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [creating, setCreating] = useState(false)

  const config = useQuery({
    queryKey: ['email-campaign-config'],
    queryFn: ({ signal }) => api<EmailCampaignConfig>('/api/v1/email-campaigns/config', { signal }),
  })
  const campaigns = useQuery({
    queryKey: ['email-campaigns'],
    queryFn: ({ signal }) => api<CampaignPage>('/api/v1/email-campaigns?limit=100', { signal }),
  })

  const sendingEnabled = config.data?.sending_enabled ?? false
  const providerLabel = config.data?.provider === 'brevo'
    ? 'Brevo HTTPS API'
    : config.data?.provider === 'smtp'
      ? 'SMTP'
      : 'Draft Mode'
  const placeholders = config.data?.placeholders?.length ? config.data.placeholders : DEFAULT_PLACEHOLDERS

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(''); setNotice(''); setCreating(true)
    try {
      const payload: Record<string, string> = { name: name.trim() }
      const sender = initialSenderEmail.trim()
      if (sender) payload.sender_email = sender
      const campaign = await api<EmailCampaign>('/api/v1/email-campaigns', {
        method: 'POST',
        body: payload,
      })
      setName('')
      setInitialSenderEmail('')
      setSelectedId(campaign.id)
      setNotice(`Campaign "${campaign.name}" created.`)
      await client.invalidateQueries({ queryKey: ['email-campaigns'] })
    } catch (reason) {
      setError(errorMessage(reason))
    } finally {
      setCreating(false)
    }
  }

  async function deleteCampaign(campaign: EmailCampaign) {
    if (!window.confirm(`Delete campaign "${campaign.name}" and its recipient list?`)) return
    setError(''); setNotice('')
    try {
      await api<void>(`/api/v1/email-campaigns/${campaign.id}`, { method: 'DELETE' })
      if (selectedId === campaign.id) setSelectedId('')
      setNotice(`Deleted campaign "${campaign.name}".`)
      await client.invalidateQueries({ queryKey: ['email-campaigns'] })
    } catch (reason) {
      setError(errorMessage(reason))
    }
  }

  return <>
    <header className="page-heading">
      <p className="eyebrow">Workspace / Email campaigns</p>
      <h1>Email campaigns</h1>
      <p className="muted">Import Excel/CSV lists or add emails manually, personalize with placeholders, and send individual emails to each business.</p>
    </header>

    <section className="panel" aria-labelledby="outbound-sending-status">
      <div className="panel-heading">
        <div>
          <h2 id="outbound-sending-status">
            {sendingEnabled ? 'Outbound delivery is enabled' : 'Outbound delivery is disabled'}
          </h2>
          <p className="muted small">
            {sendingEnabled
              ? `${providerLabel} delivery is active (up to ${config.data?.max_batch_size ?? 250} emails per send batch). Each business receives its own separate email.`
              : 'Set BLI_EMAIL_SENDING_ENABLED=1 and BREVO_API_KEY (recommended for Render Free) or SMTP_HOST/SMTP_USERNAME/SMTP_PASSWORD to send campaigns.'}
          </p>
        </div>
        <span className={sendingEnabled ? 'badge-enabled' : 'badge-disabled'}>
          {sendingEnabled ? `${providerLabel} Ready` : 'Draft Mode'}
        </span>
      </div>
    </section>

    {notice && <p className="notice" role="status">{notice}</p>}
    {error && <p className="error" role="alert">{error}</p>}

    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>Campaigns</h2>
          <p className="muted small">Create a new campaign or open an existing one to edit recipients, sender, and message.</p>
        </div>
      </div>
      <form className="campaign-grid" onSubmit={create}>
        <label>
          New campaign name
          <input
            required
            minLength={1}
            maxLength={120}
            placeholder="e.g. Nepal Trekking Partners"
            value={name}
            disabled={creating}
            onChange={event => setName(event.target.value)}
          />
        </label>
        <label>
          Sender email (optional)
          <input
            type="email"
            maxLength={320}
            placeholder={config.data?.default_sender_email ?? 'you@company.com'}
            value={initialSenderEmail}
            disabled={creating}
            onChange={event => setInitialSenderEmail(event.target.value)}
          />
        </label>
        <div>
          <button className="primary" type="submit" disabled={creating}>
            {creating ? 'Creating…' : 'Create campaign'}
          </button>
        </div>
      </form>

      {campaigns.isPending && <p role="status">Loading campaigns…</p>}
      {campaigns.isError && (
        <p className="error" role="alert">
          {errorMessage(campaigns.error)}{' '}
          <button className="secondary" type="button" onClick={() => void campaigns.refetch()}>Retry</button>
        </p>
      )}
      {campaigns.data && (campaigns.data.items.length === 0
        ? <p className="muted">No campaigns yet. Create one above to get started.</p>
        : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Campaign</th>
                  <th>Sender</th>
                  <th>Status</th>
                  <th>Recipients</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.data.items.map(campaign => (
                  <tr key={campaign.id}>
                    <td><strong>{campaign.name}</strong></td>
                    <td className="muted small">{campaign.sender_email || 'Not set'}</td>
                    <td><span className="status">{campaign.status}</span></td>
                    <td>{campaign.recipient_count}</td>
                    <td>
                      <div className="actions">
                        <button
                          className={selectedId === campaign.id ? 'primary' : 'secondary'}
                          type="button"
                          onClick={() => setSelectedId(campaign.id)}
                        >
                          {selectedId === campaign.id ? 'Opened' : 'Open'}
                        </button>
                        <button
                          className="danger"
                          type="button"
                          disabled={campaign.status === 'sending'}
                          onClick={() => void deleteCampaign(campaign)}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
    </section>

    {selectedId && (
      <CampaignWorkspace
        key={selectedId}
        campaignId={selectedId}
        config={config.data ?? null}
        placeholders={placeholders}
        onUpdated={async message => {
          setNotice(message)
          setError('')
          await client.invalidateQueries({ queryKey: ['email-campaigns'] })
        }}
        onError={message => {
          if (message) setNotice('')
          setError(message)
        }}
      />
    )}

    <GlobalSuppression
      onUpdated={async message => {
        setNotice(message)
        setError('')
        await client.invalidateQueries({ queryKey: ['email-campaign-recipients'] })
      }}
      onError={message => {
        setNotice('')
        setError(message)
      }}
    />
  </>
}

function GlobalSuppression({
  onUpdated,
  onError,
}: {
  onUpdated: (message: string) => Promise<void>
  onError: (message: string) => void
}) {
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const email = new FormData(form).get('suppressed_email')
    setBusy(true)
    try {
      const result = await api<{ added: boolean }>('/api/v1/email-campaigns/suppression', {
        method: 'POST',
        body: { email },
      })
      form.reset()
      await onUpdated(
        result.added
          ? 'Address added to the workspace-wide suppression list.'
          : 'Address was already suppressed.',
      )
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="panel">
      <details>
        <summary><strong>Global do-not-contact list (suppression)</strong></summary>
        <p className="muted small" style={{ marginTop: '.6rem' }}>
          Add an address to exclude it from future imports and immediately suppress it in pending campaigns.
        </p>
        <form className="actions" style={{ marginTop: '.6rem' }} onSubmit={submit}>
          <label className="grow">
            Business email
            <input type="email" name="suppressed_email" required maxLength={320} disabled={busy} />
          </label>
          <button className="secondary" type="submit" disabled={busy}>Suppress address</button>
        </form>
      </details>
    </section>
  )
}

function CampaignWorkspace({
  campaignId,
  config,
  placeholders,
  onUpdated,
  onError,
}: {
  campaignId: string
  config: EmailCampaignConfig | null
  placeholders: string[]
  onUpdated: (message: string) => Promise<void>
  onError: (message: string) => void
}) {
  const client = useQueryClient()
  const [recipientTab, setRecipientTab] = useState<'import' | 'manual'>('import')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<CampaignImportPreview | null>(null)
  const [testEmail, setTestEmail] = useState('')
  const [busy, setBusy] = useState(false)

  const campaign = useQuery({
    queryKey: ['email-campaign', campaignId],
    queryFn: ({ signal }) => api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}`, { signal }),
  })
  const recipients = useQuery({
    queryKey: ['email-campaign-recipients', campaignId],
    queryFn: ({ signal }) => api<RecipientPage>(`/api/v1/email-campaigns/${campaignId}/recipients?limit=100`, { signal }),
  })
  const templates = useQuery({
    queryKey: ['email-campaign-templates'],
    queryFn: ({ signal }) => api<TemplatePage>('/api/v1/email-templates', { signal }),
  })

  async function refreshCampaign() {
    await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
    await client.invalidateQueries({ queryKey: ['email-campaign-recipients', campaignId] })
  }

  async function saveSender(senderName: string, senderEmail: string, replyToEmail: string) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/sender`, {
        method: 'PATCH',
        body: {
          sender_name: senderName.trim() || null,
          sender_email: senderEmail.trim() || null,
          reply_to_email: replyToEmail.trim() || null,
        },
      })
      await refreshCampaign()
      await onUpdated('Sender details saved.')
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function saveContent(subject: string, bodyText: string) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/content`, {
        method: 'PATCH',
        body: { subject, body_text: bodyText },
      })
      await refreshCampaign()
      await onUpdated('Campaign message saved.')
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function confirmLawfulBasis(confirmed: boolean) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/lawful-basis`, {
        method: 'PATCH',
        body: { confirmed },
      })
      await refreshCampaign()
      await onUpdated(confirmed ? 'Lawful-basis acknowledgement recorded.' : 'Acknowledgement removed.')
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function processFile(importFile: File, isPreview: boolean) {
    setBusy(true); onError('')
    try {
      const result = await uploadCampaignImport(campaignId, importFile, isPreview)
      if (isPreview) {
        const previewData = result as CampaignImportPreview
        setPreview(previewData)
        await onUpdated(`Previewed ${previewData.total_rows} row(s) -> ${previewData.valid_rows} valid recipient email(s). Nothing imported yet.`)
      } else {
        const imported = result as CampaignImportResult
        setPreview(null)
        await refreshCampaign()
        await onUpdated(`Added ${imported.added}; suppressed ${imported.suppressed}; skipped duplicates ${imported.skipped_duplicates}; issues ${imported.invalid_rows.length}.`)
        if (imported.invalid_rows.length) {
          setPreview({
            total_rows: imported.added + imported.suppressed + imported.skipped_duplicates + imported.invalid_rows.length,
            valid_rows: imported.added + imported.suppressed + imported.skipped_duplicates,
            errors: imported.invalid_rows,
          })
        }
      }
    } catch (reason) {
      onError(reason instanceof Error && !(reason instanceof TypeError) ? reason.message : errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function addManualRecipient(payload: {
    email: string
    business_name: string
    contact_person: string
    city: string
    country: string
    website: string
    category: string
    phone: string
    address: string
  }) {
    setBusy(true); onError('')
    try {
      const result = await api<ManualRecipientResult>(`/api/v1/email-campaigns/${campaignId}/recipients`, {
        method: 'POST',
        body: {
          email: payload.email,
          business_name: payload.business_name.trim() || null,
          contact_person: payload.contact_person.trim() || null,
          city: payload.city.trim() || null,
          country: payload.country.trim() || null,
          website: payload.website.trim() || null,
          category: payload.category.trim() || null,
          phone: payload.phone.trim() || null,
          address: payload.address.trim() || null,
        },
      })
      await refreshCampaign()
      const invalidNote = result.invalid_emails.length
        ? `; invalid: ${result.invalid_emails.join(', ')}`
        : ''
      await onUpdated(
        `Added ${result.added}; suppressed ${result.suppressed}; skipped duplicates ${result.skipped_duplicates}${invalidNote}.`,
      )
      return true
    } catch (reason) {
      onError(errorMessage(reason))
      return false
    } finally {
      setBusy(false)
    }
  }

  async function removeRecipient(recipientId: string) {
    setBusy(true)
    try {
      await api<void>(`/api/v1/email-campaigns/${campaignId}/recipients/${recipientId}`, {
        method: 'DELETE',
      })
      await refreshCampaign()
      await onUpdated('Recipient removed.')
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function applyTemplate(templateId: string) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/template`, {
        method: 'POST',
        body: { template_id: templateId },
      })
      await refreshCampaign()
      await onUpdated('Template applied to campaign.')
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function sendTest() {
    const target = testEmail.trim()
    if (!target) return
    setBusy(true); onError('')
    try {
      const result = await campaignApi<TestSendResult>(`/api/v1/email-campaigns/${campaignId}/test-send`, {
        method: 'POST',
        body: { recipient_email: target },
      })
      await onUpdated(`Test email sent to ${result.recipient_email}.`)
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function retryFailed() {
    setBusy(true); onError('')
    try {
      const result = await campaignApi<RetryFailedResult>(`/api/v1/email-campaigns/${campaignId}/retry-failed`, {
        method: 'POST',
      })
      await refreshCampaign()
      await onUpdated(`Moved ${result.reset_count} failed recipient(s) back to pending.`)
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  async function sendCampaign(pendingCount: number) {
    if (!window.confirm(`Send individual personalized emails to ${pendingCount} pending recipient(s)?`)) return
    setBusy(true); onError('')
    try {
      const result = await campaignApi<CampaignLaunchResult>(`/api/v1/email-campaigns/${campaignId}/launch`, {
        method: 'POST',
      })
      await refreshCampaign()
      await onUpdated(
        `Campaign ${result.status}: sent ${result.sent}, failed ${result.failed}, skipped suppressed ${result.skipped_suppressed}, remaining pending ${result.remaining_pending}.`,
      )
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  if (campaign.isPending) return <section className="panel"><p role="status">Loading campaign…</p></section>
  if (campaign.isError) return <section className="panel"><p className="error" role="alert">{errorMessage(campaign.error)}</p></section>

  const value = campaign.data
  const counts = value.status_counts ?? {}
  const pendingCount = counts.pending ?? recipients.data?.items.filter(r => r.status === 'pending').length ?? 0
  const sentCount = counts.sent ?? 0
  const failedCount = counts.failed ?? 0
  const suppressedCount = counts.suppressed ?? 0
  const sendingEnabled = config?.sending_enabled ?? false
  const firstRecipient = recipients.data?.items[0] ?? null
  const canSend = sendingEnabled && value.lawful_basis_confirmed && Boolean(value.sender_email || config?.default_sender_email) && Boolean(value.subject_template && value.body_text_template) && pendingCount > 0

  return (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <h2>{value.name}</h2>
          <p className="muted small">
            Status: <strong>{value.status}</strong> · From: <strong>{value.sender_email || config?.default_sender_email || 'Not set'}</strong>
          </p>
        </div>
        <div className="stat-row" aria-label="Recipient summary">
          <span className="stat-pill">Total {value.recipient_count}</span>
          <span className="stat-pill stat-pill-pending">Pending {pendingCount}</span>
          <span className="stat-pill stat-pill-sent">Sent {sentCount}</span>
          <span className="stat-pill stat-pill-failed">Failed {failedCount}</span>
          {suppressedCount > 0 && <span className="stat-pill">Suppressed {suppressedCount}</span>}
        </div>
      </div>

      {/* 1. Sender configuration */}
      <div className="subsection">
        <h3>1. Sender email</h3>
        <SenderForm
          key={`${campaignId}-sender-${value.updated_at}`}
          campaign={value}
          defaultSenderEmail={config?.default_sender_email ?? null}
          defaultSenderName={config?.default_sender_name ?? null}
          allowedSenders={config?.allowed_senders ?? []}
          busy={busy}
          onSave={saveSender}
        />
      </div>

      {/* 2. Recipients: Excel/CSV Import + Manual Add */}
      <div className="subsection">
        <h3>2. Add recipients</h3>
        <div className="campaign-tabs" role="tablist" aria-label="Add recipients method">
          <button
            className={recipientTab === 'import' ? 'primary' : 'secondary'}
            type="button"
            role="tab"
            aria-selected={recipientTab === 'import'}
            onClick={() => setRecipientTab('import')}
          >
            Import from Excel / CSV
          </button>
          <button
            className={recipientTab === 'manual' ? 'primary' : 'secondary'}
            type="button"
            role="tab"
            aria-selected={recipientTab === 'manual'}
            onClick={() => setRecipientTab('manual')}
          >
            Add email manually
          </button>
        </div>

        {recipientTab === 'import' ? (
          <div className="form-stack">
            <p className="muted small">
              Upload an <code>.xlsx</code> or <code>.csv</code> file (up to 5 MiB and 1,000 rows). Uses the <strong>Email</strong> or <strong>Emails</strong> column — if a single row has multiple emails (separated by <code>;</code>, <code>,</code>, or line breaks), each becomes its own recipient automatically. Extra columns from exports are handled cleanly.
            </p>
            <div className="actions">
              <input
                type="file"
                accept=".csv,.xlsx"
                aria-label="Spreadsheet file"
                disabled={busy}
                onChange={event => {
                  setFile(event.target.files?.[0] ?? null)
                  setPreview(null)
                }}
              />
              <button
                className="secondary"
                type="button"
                disabled={busy || !file}
                onClick={() => file && void processFile(file, true)}
              >
                Preview import
              </button>
              <button
                className="primary"
                type="button"
                disabled={busy || !file || !preview || preview.valid_rows === 0}
                onClick={() => file && void processFile(file, false)}
              >
                Import valid rows
              </button>
            </div>
            {preview && (
              <div role="status" className="notice">
                <strong>
                  {preview.valid_rows} valid recipient email(s) from {preview.total_rows} row(s).
                  {preview.errors.length ? ` ${preview.errors.length} issue(s) to review.` : ' No errors.'}
                </strong>
                {preview.sample_recipients && preview.sample_recipients.length > 0 && (
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr><th>Business</th><th>Email</th><th>Location</th></tr>
                      </thead>
                      <tbody>
                        {preview.sample_recipients.map(item => (
                          <tr key={`${item.email}-${item.business_name}`}>
                            <td>{item.business_name}</td>
                            <td>{item.email}</td>
                            <td>{[item.city, item.country].filter(Boolean).join(', ') || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {preview.valid_rows > preview.sample_recipients.length && (
                      <p className="muted small">Showing first {preview.sample_recipients.length} of {preview.valid_rows} recipients.</p>
                    )}
                  </div>
                )}
                {preview.errors.length > 0 && (
                  <ul>
                    {preview.errors.slice(0, 20).map(issue => (
                      <li key={`${issue.row}-${issue.message}`}>Row {issue.row}: {issue.message}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        ) : (
          <ManualRecipientForm busy={busy} onAdd={addManualRecipient} />
        )}
      </div>

      {/* 3. Message & Placeholders */}
      <div className="subsection">
        <h3>3. Message &amp; personalization</h3>
        {templates.data?.items.length ? (
          <label>
            Apply saved template
            <select
              defaultValue=""
              disabled={busy}
              onChange={event => {
                if (event.target.value) void applyTemplate(event.target.value)
                event.target.value = ''
              }}
            >
              <option value="">Choose a template</option>
              {templates.data.items.map(template => (
                <option key={template.id} value={template.id}>{template.name}</option>
              ))}
            </select>
          </label>
        ) : null}

        <CampaignContentForm
          key={`${campaignId}-content-${value.updated_at}`}
          campaign={value}
          placeholders={placeholders}
          sampleRecipient={firstRecipient}
          busy={busy}
          onSave={saveContent}
        />

        <TemplateCreator
          onCreated={async () => {
            await client.invalidateQueries({ queryKey: ['email-campaign-templates'] })
            await onUpdated('Reusable template saved.')
          }}
          onError={onError}
        />
      </div>

      {/* 4. Recipients preview & send */}
      <div className="subsection">
        <h3>4. Recipients &amp; send</h3>
        <div className="notice">
          <strong>Confirm permission before sending.</strong> Do not email contacts without an appropriate lawful basis and respect opt-outs.
        </div>
        <label className="small" style={{ display: 'flex', alignItems: 'center', gap: '.5rem' }}>
          <input
            type="checkbox"
            style={{ width: 'auto' }}
            checked={value.lawful_basis_confirmed}
            disabled={busy}
            onChange={event => void confirmLawfulBasis(event.target.checked)}
          />
          I confirm that I have reviewed and recorded a lawful basis for this campaign.
        </label>

        {sendingEnabled && (
          <div className="actions">
            <label className="grow">
              Send a test email first
              <input
                type="email"
                placeholder="your-email@company.com"
                value={testEmail}
                disabled={busy}
                onChange={event => setTestEmail(event.target.value)}
              />
            </label>
            <button
              className="secondary"
              type="button"
              disabled={busy || !testEmail.trim() || !value.subject_template || !value.body_text_template}
              onClick={() => void sendTest()}
            >
              Send test email
            </button>
          </div>
        )}

        <div className="actions">
          {sendingEnabled ? (
            <button
              className="primary"
              type="button"
              disabled={busy || !canSend}
              onClick={() => void sendCampaign(pendingCount)}
            >
              {pendingCount > 0
                ? `Send to ${pendingCount} pending recipient(s)`
                : 'No pending recipients'}
            </button>
          ) : (
            <button className="secondary" type="button" disabled>
              Sending is disabled
            </button>
          )}
          {failedCount > 0 && (
            <button
              className="secondary"
              type="button"
              disabled={busy || value.status === 'sending'}
              onClick={() => void retryFailed()}
            >
              Retry failed ({failedCount})
            </button>
          )}
          {sendingEnabled && !canSend && pendingCount > 0 && (
            <span className="muted small">
              To enable send: set a sender email, save subject &amp; body, and tick the lawful-basis box.
            </span>
          )}
        </div>

        {recipients.isPending && <p role="status">Loading recipients…</p>}
        {recipients.isError && <p role="alert" className="error">{errorMessage(recipients.error)}</p>}
        {recipients.data && (recipients.data.items.length
          ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Business</th>
                    <th>Email</th>
                    <th>Status</th>
                    <th>Preview</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {recipients.data.items.map(recipient => (
                    <tr key={recipient.id}>
                      <td>
                        {recipient.business_name}
                        <div className="muted small">
                          {[recipient.city, recipient.country].filter(Boolean).join(', ')}
                        </div>
                      </td>
                      <td>{recipient.email}</td>
                      <td>
                        <span className={`status ${recipient.status === 'sent' ? 'status-completed' : recipient.status === 'failed' ? 'status-failed' : ''}`}>
                          {recipient.status}
                        </span>
                        {recipient.last_error_code && (
                          <div className="muted small">{recipient.last_error_code}</div>
                        )}
                      </td>
                      <td>
                        <details>
                          <summary>Preview</summary>
                          <strong>{recipient.rendered_subject || '(No subject yet)'}</strong>
                          <pre className="campaign-preview">{recipient.rendered_body_text || '(No body yet)'}</pre>
                        </details>
                      </td>
                      <td>
                        <button
                          className="danger"
                          type="button"
                          disabled={busy || value.status === 'sending'}
                          onClick={() => void removeRecipient(recipient.id)}
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
          : <p className="muted">No recipients yet. Import an Excel/CSV file or add emails manually above.</p>)}
        {recipients.data?.has_more && (
          <p className="muted small">Showing the first 100 recipients.</p>
        )}
      </div>
    </section>
  )
}

function SenderForm({
  campaign,
  defaultSenderEmail,
  defaultSenderName,
  allowedSenders,
  busy,
  onSave,
}: {
  campaign: EmailCampaign
  defaultSenderEmail: string | null
  defaultSenderName: string | null
  allowedSenders: string[]
  busy: boolean
  onSave: (senderName: string, senderEmail: string, replyToEmail: string) => Promise<void>
}) {
  const [senderName, setSenderName] = useState(campaign.sender_name ?? defaultSenderName ?? '')
  const [senderEmail, setSenderEmail] = useState(campaign.sender_email ?? defaultSenderEmail ?? '')
  const [replyToEmail, setReplyToEmail] = useState(campaign.reply_to_email ?? '')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void onSave(senderName, senderEmail, replyToEmail)
  }

  return (
    <form className="campaign-grid" onSubmit={submit}>
      <label>
        Sender name
        <input
          maxLength={120}
          placeholder="e.g. Aspiration Asia Trekking"
          value={senderName}
          disabled={busy}
          onChange={event => setSenderName(event.target.value)}
        />
      </label>
      <label>
        Sender email
        <input
          type="email"
          required
          maxLength={320}
          placeholder="sales@yourcompany.com"
          value={senderEmail}
          disabled={busy}
          onChange={event => setSenderEmail(event.target.value)}
        />
      </label>
      <label>
        Reply-to email (optional)
        <input
          type="email"
          maxLength={320}
          placeholder="info@yourcompany.com"
          value={replyToEmail}
          disabled={busy}
          onChange={event => setReplyToEmail(event.target.value)}
        />
      </label>
      <div>
        <button className="secondary" type="submit" disabled={busy}>Save sender</button>
      </div>
      {allowedSenders.length > 0 && (
        <p className="muted small" style={{ gridColumn: '1 / -1' }}>
          Approved sender addresses: {allowedSenders.join(', ')}
        </p>
      )}
    </form>
  )
}

function ManualRecipientForm({
  busy,
  onAdd,
}: {
  busy: boolean
  onAdd: (payload: {
    email: string
    business_name: string
    contact_person: string
    city: string
    country: string
    website: string
    category: string
    phone: string
    address: string
  }) => Promise<boolean>
}) {
  const [email, setEmail] = useState('')
  const [businessName, setBusinessName] = useState('')
  const [contactPerson, setContactPerson] = useState('')
  const [city, setCity] = useState('')
  const [country, setCountry] = useState('')
  const [website, setWebsite] = useState('')
  const [category, setCategory] = useState('')
  const [phone, setPhone] = useState('')
  const [address, setAddress] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const ok = await onAdd({
      email,
      business_name: businessName,
      contact_person: contactPerson,
      city,
      country,
      website,
      category,
      phone,
      address,
    })
    if (ok) {
      setEmail('')
      setBusinessName('')
      setContactPerson('')
      setCity('')
      setCountry('')
      setWebsite('')
      setCategory('')
      setPhone('')
      setAddress('')
    }
  }

  return (
    <form className="form-stack" onSubmit={submit}>
      <div className="campaign-grid">
        <label>
          Email address(es)
          <input
            required
            placeholder="sales@example.com; info@other.com"
            value={email}
            disabled={busy}
            onChange={event => setEmail(event.target.value)}
          />
        </label>
        <label>
          Business name (optional)
          <input
            maxLength={300}
            placeholder="Defaults to email domain if blank"
            value={businessName}
            disabled={busy}
            onChange={event => setBusinessName(event.target.value)}
          />
        </label>
        <label>
          Contact person (optional)
          <input
            maxLength={200}
            placeholder="e.g. Alex"
            value={contactPerson}
            disabled={busy}
            onChange={event => setContactPerson(event.target.value)}
          />
        </label>
      </div>
      <details>
        <summary className="small muted">More business fields for placeholders (city, country, website, category, phone, address)</summary>
        <div className="campaign-grid" style={{ marginTop: '.6rem' }}>
          <label>City<input maxLength={256} value={city} disabled={busy} onChange={event => setCity(event.target.value)} /></label>
          <label>Country<input maxLength={128} value={country} disabled={busy} onChange={event => setCountry(event.target.value)} /></label>
          <label>Website<input maxLength={2048} value={website} disabled={busy} onChange={event => setWebsite(event.target.value)} /></label>
          <label>Category<input maxLength={256} value={category} disabled={busy} onChange={event => setCategory(event.target.value)} /></label>
          <label>Phone<input maxLength={128} value={phone} disabled={busy} onChange={event => setPhone(event.target.value)} /></label>
          <label>Address<input maxLength={1000} value={address} disabled={busy} onChange={event => setAddress(event.target.value)} /></label>
        </div>
      </details>
      <p className="muted small">Tip: paste multiple emails separated by comma or semicolon to add them as separate recipients.</p>
      <div>
        <button className="primary" type="submit" disabled={busy || !email.trim()}>Add email</button>
      </div>
    </form>
  )
}

function CampaignContentForm({
  campaign,
  placeholders,
  sampleRecipient,
  busy,
  onSave,
}: {
  campaign: EmailCampaign
  placeholders: string[]
  sampleRecipient: Recipient | null
  busy: boolean
  onSave: (subject: string, bodyText: string) => Promise<void>
}) {
  const [subject, setSubject] = useState(campaign.subject_template ?? '')
  const [bodyText, setBodyText] = useState(campaign.body_text_template ?? '')
  const [activeField, setActiveField] = useState<'subject' | 'body'>('body')
  const subjectRef = useRef<HTMLInputElement>(null)
  const bodyRef = useRef<HTMLTextAreaElement>(null)

  function insertPlaceholder(field: string) {
    const token = `{${field}}`
    if (activeField === 'subject' && subjectRef.current) {
      const el = subjectRef.current
      const start = el.selectionStart ?? subject.length
      const end = el.selectionEnd ?? subject.length
      setSubject(current => current.slice(0, start) + token + current.slice(end))
      el.focus()
      return
    }
    const el = bodyRef.current
    const start = el?.selectionStart ?? bodyText.length
    const end = el?.selectionEnd ?? bodyText.length
    setBodyText(current => current.slice(0, start) + token + current.slice(end))
    el?.focus()
  }

  const sampleValues: Record<string, string> = sampleRecipient
    ? {
        business_name: sampleRecipient.business_name,
        contact_person: sampleRecipient.contact_person ?? '',
        city: sampleRecipient.city ?? '',
        country: sampleRecipient.country ?? '',
        location: [sampleRecipient.city, sampleRecipient.country].filter(Boolean).join(', '),
        website: sampleRecipient.website ?? '',
        email: sampleRecipient.email,
        address: sampleRecipient.address ?? '',
        category: sampleRecipient.category ?? '',
        phone: sampleRecipient.phone ?? '',
      }
    : {
        business_name: 'Himalayan Adventures',
        contact_person: 'Alex',
        city: 'London',
        country: 'United Kingdom',
        location: 'London, United Kingdom',
        website: 'https://example.com',
        email: 'sales@example.com',
        address: '123 High Street',
        category: 'Tour Operator',
        phone: '+44 20 7946 0958',
      }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void onSave(subject, bodyText)
  }

  return (
    <form className="form-stack" onSubmit={submit}>
      <div>
        <p className="muted small" style={{ marginBottom: '.4rem' }}>
          Click a placeholder to insert into <strong>{activeField === 'subject' ? 'Subject' : 'Message body'}</strong>:
        </p>
        <div className="placeholder-bar">
          {placeholders.map(field => (
            <button
              key={field}
              type="button"
              className="chip-button"
              disabled={busy}
              onClick={() => insertPlaceholder(field)}
            >
              {`{${field}}`}
            </button>
          ))}
        </div>
      </div>

      <label>
        Subject
        <input
          ref={subjectRef}
          name="subject"
          required
          maxLength={998}
          placeholder="Partnership opportunity with {business_name}"
          value={subject}
          disabled={busy}
          onFocus={() => setActiveField('subject')}
          onChange={event => setSubject(event.target.value)}
        />
      </label>

      <label>
        Plain-text body
        <textarea
          ref={bodyRef}
          name="body_text"
          required
          maxLength={100_000}
          rows={8}
          placeholder={'Hello {business_name},\n\nI noticed your work in {location}...'}
          value={bodyText}
          disabled={busy}
          onFocus={() => setActiveField('body')}
          onChange={event => setBodyText(event.target.value)}
        />
      </label>

      {(subject.trim() || bodyText.trim()) && (
        <div className="live-preview-box" aria-label="Live message preview">
          <p className="eyebrow">
            Live preview ({sampleRecipient ? sampleRecipient.business_name : 'sample business'})
          </p>
          <strong>{renderPreviewText(subject, sampleValues) || '(Empty subject)'}</strong>
          <pre className="campaign-preview">{renderPreviewText(bodyText, sampleValues) || '(Empty body)'}</pre>
        </div>
      )}

      <div>
        <button className="primary" type="submit" disabled={busy}>Save message</button>
      </div>
    </form>
  )
}

function TemplateCreator({
  onCreated,
  onError,
}: {
  onCreated: () => Promise<void>
  onError: (message: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    setBusy(true)
    try {
      await api<Template>('/api/v1/email-templates', {
        method: 'POST',
        body: {
          name: data.get('template_name'),
          subject: data.get('template_subject'),
          body_text: data.get('template_body'),
        },
      })
      form.reset()
      setOpen(false)
      await onCreated()
    } catch (reason) {
      onError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="feature-form">
      <button className="secondary" type="button" onClick={() => setOpen(value => !value)}>
        {open ? 'Cancel template creation' : 'Save as reusable template'}
      </button>
      {open && (
        <form className="form-stack" onSubmit={save}>
          <label>Template name<input name="template_name" required maxLength={100} disabled={busy} /></label>
          <label>Subject<input name="template_subject" required maxLength={998} disabled={busy} /></label>
          <label>Plain-text body<textarea name="template_body" required maxLength={100_000} rows={6} disabled={busy} /></label>
          <button className="primary" type="submit" disabled={busy}>Save template</button>
        </form>
      )}
    </div>
  )
}
