import { useState } from 'react'
import type { FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  api,
  errorMessage,
  uploadCampaignImport,
} from '../api/client'
import type {
  CampaignImportPreview,
  CampaignImportResult,
  EmailCampaign,
} from '../api/client'
import type { StoredBusiness, StoredBusinessPage } from '../api/types'

type CampaignPage = { items: EmailCampaign[]; has_more: boolean }
type Recipient = {
  id: string
  business_name: string
  email: string
  country: string | null
  city: string | null
  status: string
  rendered_subject: string | null
  rendered_body_text: string | null
}
type RecipientPage = { items: Recipient[]; has_more: boolean }
type Template = { id: string; name: string; subject_template: string; body_text_template: string }
type TemplatePage = { items: Template[] }

export default function EmailCampaigns() {
  const client = useQueryClient()
  const [selectedId, setSelectedId] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const campaigns = useQuery({
    queryKey: ['email-campaigns'],
    queryFn: ({ signal }) => api<CampaignPage>('/api/v1/email-campaigns?limit=100', { signal }),
  })

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(''); setNotice('')
    try {
      const campaign = await api<EmailCampaign>('/api/v1/email-campaigns', {
        method: 'POST',
        body: { name: name.trim() },
      })
      setName('')
      setSelectedId(campaign.id)
      setNotice('Draft campaign created.')
      await client.invalidateQueries({ queryKey: ['email-campaigns'] })
    } catch (reason) { setError(errorMessage(reason)) }
  }

  return <>
    <header className="page-heading">
      <p className="eyebrow">Workspace / Email campaigns</p>
      <h1>Email campaign drafts</h1>
      <p className="muted">Import and preview business contacts, then prepare personalized plain-text drafts.</p>
    </header>
    <section className="panel" aria-labelledby="outbound-sending-status">
      <h2 id="outbound-sending-status">Outbound delivery is disabled</h2>
      <p className="muted">This workspace does not send email. No provider or sender has been approved. Campaigns can only be drafted and previewed.</p>
    </section>
    <GlobalSuppression onUpdated={async message => {
      setNotice(message)
      setError('')
      await client.invalidateQueries({ queryKey: ['email-campaign-recipients'] })
    }} onError={message => { setNotice(''); setError(message) }} />
    {notice && <p className="notice" role="status">{notice}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <section className="panel">
      <div className="panel-heading">
        <div><h2>Your campaign drafts</h2><p className="muted small">Only you can view and edit your drafts.</p></div>
      </div>
      <form className="actions" onSubmit={create}>
        <label className="grow">New campaign name<input required minLength={1} maxLength={120} value={name} onChange={event => setName(event.target.value)} /></label>
        <button className="primary" type="submit">Create draft</button>
      </form>
      {campaigns.isPending && <p role="status">Loading campaigns…</p>}
      {campaigns.isError && <p className="error" role="alert">{errorMessage(campaigns.error)} <button className="secondary" onClick={() => void campaigns.refetch()}>Retry</button></p>}
      {campaigns.data && (campaigns.data.items.length === 0
        ? <p className="muted">No campaigns yet.</p>
        : <div className="table-scroll"><table><thead><tr><th>Campaign</th><th>Status</th><th>Recipients</th><th>Action</th></tr></thead><tbody>
          {campaigns.data.items.map(campaign => <tr key={campaign.id}><td>{campaign.name}</td><td>{campaign.status}</td><td>{campaign.recipient_count}</td><td><button className="secondary" type="button" onClick={() => setSelectedId(campaign.id)}>{selectedId === campaign.id ? 'Selected' : 'Open'}</button></td></tr>)}
        </tbody></table></div>)}
    </section>
    {selectedId && <CampaignWorkspace
      key={selectedId}
      campaignId={selectedId}
      onUpdated={async message => {
        setNotice(message)
        setError('')
        await client.invalidateQueries({ queryKey: ['email-campaigns'] })
      }}
      onError={message => { setNotice(''); setError(message) }}
    />}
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
      await onUpdated(result.added
        ? 'Address added to the workspace-wide suppression list.'
        : 'Address was already suppressed.')
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }
  return <section className="panel">
    <h2>Global suppression</h2>
    <p className="muted small">Add an address to the workspace-wide do-not-contact list. Future imports will exclude it; pending drafts are suppressed immediately.</p>
    <form className="actions" onSubmit={submit}>
      <label className="grow">Business email<input type="email" name="suppressed_email" required maxLength={320} disabled={busy} /></label>
      <button className="secondary" type="submit" disabled={busy}>Suppress address</button>
    </form>
  </section>
}

function CampaignWorkspace({
  campaignId,
  onUpdated,
  onError,
}: {
  campaignId: string
  onUpdated: (message: string) => Promise<void>
  onError: (message: string) => void
}) {
  const client = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<CampaignImportPreview | null>(null)
  const [selectedBusinesses, setSelectedBusinesses] = useState<string[]>([])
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
  const businesses = useQuery({
    queryKey: ['email-campaign-stored-businesses'],
    queryFn: ({ signal }) => api<StoredBusinessPage>('/api/v1/businesses?limit=100&offset=0', { signal }),
  })

  async function saveContent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/content`, {
        method: 'PATCH',
        body: { subject: form.get('subject'), body_text: form.get('body_text') },
      })
      await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
      await client.invalidateQueries({ queryKey: ['email-campaign-recipients', campaignId] })
      await onUpdated('Campaign message saved.')
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }

  async function confirmLawfulBasis(confirmed: boolean) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/lawful-basis`, {
        method: 'PATCH', body: { confirmed },
      })
      await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
      await onUpdated(confirmed ? 'Lawful-basis acknowledgement recorded.' : 'Acknowledgement removed.')
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }

  async function processFile(importFile: File, isPreview: boolean) {
    setBusy(true); onError('')
    try {
      const result = await uploadCampaignImport(campaignId, importFile, isPreview)
      if (isPreview) {
        setPreview(result as CampaignImportPreview)
        await onUpdated(`Previewed ${(result as CampaignImportPreview).total_rows} rows. Nothing was imported.`)
      } else {
        const imported = result as CampaignImportResult
        setPreview(null)
        await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
        await client.invalidateQueries({ queryKey: ['email-campaign-recipients', campaignId] })
        await onUpdated(`Added ${imported.added}; suppressed ${imported.suppressed}; skipped duplicates ${imported.skipped_duplicates}; invalid rows ${imported.invalid_rows.length}.`)
        if (imported.invalid_rows.length) setPreview({
          total_rows: imported.added + imported.suppressed + imported.skipped_duplicates + imported.invalid_rows.length,
          valid_rows: imported.added + imported.suppressed + imported.skipped_duplicates,
          errors: imported.invalid_rows,
        })
      }
    } catch (reason) { onError(reason instanceof Error && !(reason instanceof TypeError) ? reason.message : errorMessage(reason)) }
    finally { setBusy(false) }
  }

  async function applyTemplate(templateId: string) {
    setBusy(true)
    try {
      await api<EmailCampaign>(`/api/v1/email-campaigns/${campaignId}/template`, { method: 'POST', body: { template_id: templateId } })
      await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
      await client.invalidateQueries({ queryKey: ['email-campaign-recipients', campaignId] })
      await onUpdated('Template applied to campaign.')
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }

  async function importBusinesses() {
    if (!selectedBusinesses.length || busy) return
    setBusy(true)
    try {
      const result = await api<{
        added: number
        suppressed: number
        skipped_duplicates: number
        invalid_contacts: number
        businesses_without_email: number
      }>(`/api/v1/email-campaigns/${campaignId}/import-businesses`, {
        method: 'POST',
        body: { business_ids: selectedBusinesses },
      })
      setSelectedBusinesses([])
      await client.invalidateQueries({ queryKey: ['email-campaign', campaignId] })
      await client.invalidateQueries({ queryKey: ['email-campaign-recipients', campaignId] })
      await onUpdated(
        `Added ${result.added}; suppressed ${result.suppressed}; skipped duplicates ${result.skipped_duplicates}; invalid contacts ${result.invalid_contacts}; selected businesses without email ${result.businesses_without_email}.`,
      )
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }

  if (campaign.isPending) return <section className="panel"><p role="status">Loading campaign…</p></section>
  if (campaign.isError) return <section className="panel"><p className="error" role="alert">{errorMessage(campaign.error)}</p></section>
  const value = campaign.data
  return <section className="panel">
    <div className="panel-heading"><div><h2>{value.name}</h2><p className="muted small">Draft status: {value.status} · {value.recipient_count} recipients</p></div></div>
    <div className="notice"><strong>Do not import contacts without an appropriate lawful basis and permission to use them for your intended communication.</strong> The acknowledgement below is a user attestation, not legal advice.</div>
    <label className="small"><input type="checkbox" checked={value.lawful_basis_confirmed} disabled={busy} onChange={event => void confirmLawfulBasis(event.target.checked)} /> I confirm that I have reviewed and recorded a lawful basis for this campaign.</label>

    <h3>Import recipients</h3>
    <p className="muted small">CSV/XLSX, up to 5 MiB and 1,000 data rows. Required columns: business name and email. Supported optional columns: country, city, website and contact person.</p>
    <div className="actions"><input type="file" accept=".csv,.xlsx" disabled={busy} onChange={event => { setFile(event.target.files?.[0] ?? null); setPreview(null) }} />
      <button className="secondary" type="button" disabled={busy || !file} onClick={() => file && void processFile(file, true)}>Preview import</button>
      <button className="primary" type="button" disabled={busy || !file || !preview || preview.valid_rows === 0} onClick={() => file && void processFile(file, false)}>Import valid rows</button></div>
    {preview && <div role="status" className="notice">Valid rows: {preview.valid_rows} of {preview.total_rows}. {preview.errors.length ? `${preview.errors.length} rows need review.` : 'No row errors.'}
      {preview.errors.length > 0 && <ul>{preview.errors.slice(0, 20).map(issue => <li key={`${issue.row}-${issue.message}`}>Row {issue.row}: {issue.message}</li>)}</ul>}
    </div>}
    <h3>Add recipients from stored businesses</h3>
    <p className="muted small">Select up to 100 canonical businesses. Their existing email contacts are copied into this campaign only; the business records remain unchanged.</p>
    {businesses.isPending && <p role="status">Loading stored businesses…</p>}
    {businesses.isError && <p className="error" role="alert">{errorMessage(businesses.error)}</p>}
    {businesses.data && <>
      {businesses.data.items.length === 0
        ? <p className="muted">No stored businesses are available.</p>
        : <div className="table-scroll"><table><thead><tr><th>Select</th><th>Business</th><th>Location</th></tr></thead><tbody>
          {businesses.data.items.map((business: StoredBusiness) => <tr key={business.id}>
            <td><input aria-label={`Select ${business.name}`} type="checkbox" disabled={busy || (!selectedBusinesses.includes(business.id) && selectedBusinesses.length >= 100)} checked={selectedBusinesses.includes(business.id)} onChange={event => setSelectedBusinesses(items => event.target.checked ? [...items, business.id] : items.filter(id => id !== business.id))} /></td>
            <td>{business.name}</td><td>{[business.city, business.country_code].filter(Boolean).join(', ') || 'Unknown'}</td>
          </tr>)}
        </tbody></table></div>}
      {businesses.data.has_more && <p className="muted small">Showing the first 100 stored businesses.</p>}
      <button className="secondary" type="button" disabled={busy || selectedBusinesses.length === 0} onClick={() => void importBusinesses()}>Import selected businesses</button>
    </>}

    <h3>Personalized plain-text message</h3>
    <p className="muted small">Available placeholders: {'{business_name}'}, {'{country}'}, {'{city}'}, {'{website}'}, {'{contact_person}'}.</p>
    {templates.data?.items.length ? <label>Apply saved template<select defaultValue="" disabled={busy} onChange={event => { if (event.target.value) void applyTemplate(event.target.value); event.target.value = '' }}><option value="">Choose a template</option>{templates.data.items.map(template => <option key={template.id} value={template.id}>{template.name}</option>)}</select></label> : null}
    <CampaignContentForm key={`${campaignId}-${campaign.data.updated_at}`} campaign={value} busy={busy} onSave={saveContent} />
    <TemplateCreator onCreated={async () => {
      await client.invalidateQueries({ queryKey: ['email-campaign-templates'] })
      await onUpdated('Reusable template saved.')
    }} onError={onError} />

    <h3>Recipient preview</h3>
    {recipients.isPending && <p role="status">Loading recipients…</p>}
    {recipients.isError && <p role="alert" className="error">{errorMessage(recipients.error)}</p>}
    {recipients.data && (recipients.data.items.length
      ? <div className="table-scroll"><table><thead><tr><th>Business</th><th>Email</th><th>Status</th><th>Personalized message</th></tr></thead><tbody>
        {recipients.data.items.map(recipient => <tr key={recipient.id}><td>{recipient.business_name}<div className="muted small">{[recipient.city, recipient.country].filter(Boolean).join(', ')}</div></td><td>{recipient.email}</td><td>{recipient.status}</td><td><details><summary>Preview</summary><strong>{recipient.rendered_subject}</strong><pre className="campaign-preview">{recipient.rendered_body_text}</pre></details></td></tr>)}
      </tbody></table></div>
      : <p className="muted">No recipients imported.</p>)}
    {recipients.data?.has_more && <p className="muted small">Showing the first 100 recipients.</p>}
    <button className="secondary" type="button" disabled>Sending is disabled</button>
  </section>
}

function CampaignContentForm({
  campaign,
  busy,
  onSave,
}: {
  campaign: EmailCampaign
  busy: boolean
  onSave: (event: FormEvent<HTMLFormElement>) => void
}) {
  return <form className="form-stack" onSubmit={onSave}>
    <label>Subject<input name="subject" required maxLength={998} defaultValue={campaign.subject_template ?? ''} disabled={busy} /></label>
    <label>Plain-text body<textarea name="body_text" required maxLength={100_000} rows={8} defaultValue={campaign.body_text_template ?? ''} disabled={busy} /></label>
    <button className="primary" type="submit" disabled={busy}>Save message</button>
  </form>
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
    const form = new FormData(event.currentTarget)
    setBusy(true)
    try {
      await api<Template>('/api/v1/email-templates', {
        method: 'POST',
        body: {
          name: form.get('template_name'),
          subject: form.get('template_subject'),
          body_text: form.get('template_body'),
        },
      })
      event.currentTarget.reset()
      setOpen(false)
      await onCreated()
    } catch (reason) { onError(errorMessage(reason)) } finally { setBusy(false) }
  }
  return <div className="feature-form">
    <button className="secondary" type="button" onClick={() => setOpen(value => !value)}>{open ? 'Cancel template creation' : 'Save as reusable template'}</button>
    {open && <form className="form-stack" onSubmit={save}>
      <label>Template name<input name="template_name" required maxLength={100} disabled={busy} /></label>
      <label>Subject<input name="template_subject" required maxLength={998} disabled={busy} /></label>
      <label>Plain-text body<textarea name="template_body" required maxLength={100_000} rows={6} disabled={busy} /></label>
      <button className="primary" type="submit" disabled={busy}>Save template</button>
    </form>}
  </div>
}
