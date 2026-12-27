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

export async function downloadLeadGroup(groupId: string, format: ExportFormat, signal?: AbortSignal): Promise<Blob> {
  const mime = format === 'csv' ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  const response = await request(`/api/v1/lead-groups/${encodeURIComponent(groupId)}/export?format=${format}`, { signal }, mime)
  if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime) throw new Error('Unexpected export response')
  return response.blob()
}
