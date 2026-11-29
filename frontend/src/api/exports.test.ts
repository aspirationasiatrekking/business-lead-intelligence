import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, downloadExport } from './client'

afterEach(() => vi.unstubAllGlobals())

describe('authenticated export requests', () => {
  it('encodes international cities and sends same-origin credentials', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('Name\nExample', { headers: { 'Content-Type': 'text/csv; charset=utf-8' } }))
    vi.stubGlobal('fetch', fetcher)
    const file = await downloadExport('FR', "L'Haÿ-les-Roses & Paris", 'csv')
    const [path, options] = fetcher.mock.calls[0]
    const url = new URL(path, 'http://127.0.0.1:5173')
    expect(url.searchParams.get('city')).toBe("L'Haÿ-les-Roses & Paris")
    expect(url.searchParams.get('format')).toBe('csv')
    expect(options.credentials).toBe('same-origin')
    expect(options.redirect).toBe('error')
    expect(await file.text()).toBe('Name\nExample')
  })
  it('rejects HTML error pages masquerading as downloads', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>login</html>', { headers: { 'Content-Type': 'text/html' } })))
    await expect(downloadExport('NP', 'Kathmandu', 'xlsx')).rejects.toThrow('Unexpected export response')
  })
  it('does not accept an unauthorized export', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 401 })))
    await expect(downloadExport('NP', 'Kathmandu', 'csv')).rejects.toMatchObject({ status: 401 })
  })
  it('rejects encoded traversal in API path segments', async () => {
    const fetcher = vi.fn()
    vi.stubGlobal('fetch', fetcher)
    await expect(api('/api/v1/%2e%2e/private')).rejects.toThrow('Invalid API path')
    expect(fetcher).not.toHaveBeenCalled()
  })
})
