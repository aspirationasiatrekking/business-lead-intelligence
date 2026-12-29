export class ApiError extends Error {
  readonly status: number
  readonly code: string | undefined

  constructor(status: number, code?: string) {
    super(status === 401 ? 'Authentication failed. Check your credentials or sign in again.'
      : status === 403 ? 'Access denied. Check your session or application configuration.'
      : status === 409 ? 'The search state changed. Check the existing search before trying again.'
      : status === 429 ? 'Too many requests. Try again later.'
      : status === 422 ? 'Please check the information you entered.'
      : status >= 500 ? 'The service is unavailable. Try again later.'
      : 'The request could not be completed.')
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

type Options = {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
}

async function request(path: string, options: Options = {}, accept = 'application/json'): Promise<Response> {
  // Do not allow absolute URLs or arbitrary destinations.
  const pathname = path.split('?', 1)[0]
 const hasUnsafeCharacters = [...path].some((char) => {
  const code = char.charCodeAt(0)
  return code <= 32 || code === 127 || char === '#'
})

if (!/^\/api\/v1\/[a-zA-Z0-9/_-]+$/.test(pathname) || hasUnsafeCharacters) {
    throw new Error('Invalid API path')
  }
  const method = options.method ?? 'GET'
  const headers = new Headers({ Accept: accept })
  if (method !== 'GET') headers.set('X-BLI-CSRF', '1')
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')
  const response = await fetch(path, {
    method, headers, credentials: 'same-origin', cache: 'no-store',
    redirect: 'error', signal: options.signal,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const code = body && typeof body === 'object' && 'code' in body &&
      typeof body.code === 'string' ? body.code : undefined
    throw new ApiError(response.status, code)
  }
  return response
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const response = await request(path, options)
  if (response.status === 204) return undefined as T
  return await response.json() as T
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Unable to reach the service. Try again.'
}

export type ExportFormat = 'csv' | 'xlsx'

export async function downloadExport(country: string, city: string | null, format: ExportFormat, signal?: AbortSignal): Promise<Blob> {
  const params = new URLSearchParams({ country_code: country, scope: city === null ? 'country' : 'city', format })
  if (city !== null) params.set('city', city)
  const mime = format === 'csv' ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const response = await request(`/api/v1/exports?${params}`, { signal }, mime)
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime) {
    throw new Error('Unexpected export response')
  }
  return response.blob()
}

export async function downloadFilteredExport(filters: URLSearchParams, format: ExportFormat, signal?: AbortSignal): Promise<Blob> {
  const params = new URLSearchParams(filters)
  params.set('format', format)
  const mime = format === 'csv' ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const response = await request(`/api/v1/filtered-exports?${params}`, { signal }, mime)
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime) throw new Error('Unexpected export response')
  return response.blob()
}

export type AllExportCount = { record_count: number }
export type AllExportDownload = { blob: Blob; rowCount: number }

export async function countAllExport(filters: URLSearchParams, signal?: AbortSignal): Promise<AllExportCount> {
  const query = new URLSearchParams(filters)
  const response = await request(`/api/v1/exports/all/count?${query}`, { signal })
  return await response.json() as AllExportCount
}

export async function downloadAllExport(filters: URLSearchParams, format: ExportFormat, signal?: AbortSignal): Promise<AllExportDownload> {
  const params = new URLSearchParams(filters)
  params.set('format', format)
  const mime = format === 'csv' ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const response = await request(`/api/v1/exports/all?${params}`, { signal }, mime)
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime) {
    throw new Error('Unexpected export response')
  }
  const rowCount = Number(response.headers.get('X-Export-Row-Count'))
  if (!Number.isSafeInteger(rowCount) || rowCount < 0) {
    throw new Error('Missing export row count')
  }
  return { blob: await response.blob(), rowCount }
}

export async function downloadLeadGroup(groupId: string, format: ExportFormat, signal?: AbortSignal): Promise<Blob> {
  const mime = format === 'csv' ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const response = await request(`/api/v1/lead-groups/${encodeURIComponent(groupId)}/export?format=${format}`, { signal }, mime)
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime) throw new Error('Unexpected export response')
  return response.blob()
}

export type EmailCampaign = {
  id: string
  name: string
  status: string
  recipient_count: number
  lawful_basis_confirmed: boolean
  sender_name?: string | null
  sender_email?: string | null
  reply_to_email?: string | null
  created_at: string
  updated_at: string
  subject_template?: string | null
  body_text_template?: string | null
  status_counts?: Record<string, number>
}

export type EmailCampaignConfig = {
  sending_enabled: boolean
  provider?: 'brevo' | 'smtp' | null
  default_sender_email: string | null
  default_sender_name: string | null
  allowed_senders: string[]
  max_batch_size: number
  placeholders: string[]
}

export type RetryFailedResult = {
  reset_count: number
}

export async function campaignApi<T>(path: string, options: Options = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers = new Headers({ Accept: 'application/json' })
  if (method !== 'GET') headers.set('X-BLI-CSRF', '1')
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')
  const response = await fetch(path, {
    method,
    headers,
    credentials: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
    signal: options.signal,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) {
    const result: unknown = await response.json().catch(() => null)
    const detail = result && typeof result === 'object' && 'detail' in result && typeof result.detail === 'string'
      ? result.detail : undefined
    if (detail) throw new Error(detail)
    throw new ApiError(response.status)
  }
  if (response.status === 204) return undefined as T
  return await response.json() as T
}

export type CampaignImportResult = {
  added: number
  suppressed: number
  skipped_duplicates: number
  invalid_rows: { row: number; message: string }[]
}

export type CampaignImportPreviewRecipient = {
  business_name: string
  email: string
  country?: string | null
  city?: string | null
  contact_person?: string | null
}

export type CampaignImportPreview = {
  total_rows: number
  valid_rows: number
  errors: { row: number; message: string }[]
  sample_recipients?: CampaignImportPreviewRecipient[]
}

export type ManualRecipientResult = {
  added: number
  suppressed: number
  skipped_duplicates: number
  invalid_emails: string[]
}

export type CampaignLaunchResult = {
  status: string
  attempted: number
  sent: number
  failed: number
  skipped_suppressed: number
  remaining_pending: number
}

export type TestSendResult = {
  sent: boolean
  recipient_email: string
  message_id: string | null
}

export function apiErrorDetail(error: unknown): string {
  return error instanceof Error ? error.message : errorMessage(error)
}

export async function uploadCampaignImport(
  campaignId: string,
  file: File,
  preview: boolean,
  signal?: AbortSignal,
): Promise<CampaignImportPreview | CampaignImportResult> {
  const format = file.name.toLowerCase().endsWith('.csv') ? 'csv'
    : file.name.toLowerCase().endsWith('.xlsx') ? 'xlsx' : null
  if (!format || file.size === 0 || file.size > 5 * 1024 * 1024) {
    throw new Error('Choose a non-empty CSV or XLSX file no larger than 5 MiB.')
  }
  const mediaType = format === 'csv' ? 'text/csv'
    : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const endpoint = `/api/v1/email-campaigns/${encodeURIComponent(campaignId)}/import${preview ? '/preview' : ''}?format=${format}`
  const response = await fetch(endpoint, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': mediaType, 'X-BLI-CSRF': '1' },
    credentials: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
    signal,
    body: file,
  })
  if (!response.ok) {
    const result: unknown = await response.json().catch(() => null)
    const code = result && typeof result === 'object' && 'code' in result && typeof result.code === 'string'
      ? result.code : undefined
    const detail = result && typeof result === 'object' && 'detail' in result && typeof result.detail === 'string'
      ? result.detail : undefined
    if (response.status < 500 && detail) throw new Error(detail)
    throw new ApiError(response.status, code)
  }
  return await response.json() as CampaignImportPreview | CampaignImportResult
}
