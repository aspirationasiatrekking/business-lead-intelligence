import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './client'

afterEach(() => vi.unstubAllGlobals())

describe('same-origin API client', () => {
  it('sends cookies and CSRF header for mutations without bearer tokens', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetcher)
    await api('/api/v1/auth/logout', { method: 'POST' })
    const [path, options] = fetcher.mock.calls[0]
    expect(path).toBe('/api/v1/auth/logout')
    expect(options.credentials).toBe('same-origin')
    expect(options.cache).toBe('no-store')
    expect(options.redirect).toBe('error')
    expect(options.headers.get('X-BLI-CSRF')).toBe('1')
    expect(options.headers.has('Authorization')).toBe(false)
  })
  it('does not expose arbitrary server messages', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 'invalid_credentials', message: 'private detail' }), { status: 401 })))
    const error = await api('/api/v1/auth/me').catch(e => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401 })
    expect(error).toBeInstanceOf(Error)

    if (!(error instanceof Error)) {
      throw new Error('Expected an Error instance')
    }

    expect(error.message).not.toContain('private detail')
  })
  it('rejects non-API destinations', async () => {
    const fetcher = vi.fn()
    vi.stubGlobal('fetch', fetcher)
    await expect(api('https://example.com/api/v1/auth/me')).rejects.toThrow('Invalid API path')
    await expect(api('/api/v1/../private')).rejects.toThrow('Invalid API path')
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('reads JSON responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"items":[]}', { status: 200 })))
    await expect(api('/api/v1/jobs?limit=10')).resolves.toEqual({ items: [] })
  })
})
