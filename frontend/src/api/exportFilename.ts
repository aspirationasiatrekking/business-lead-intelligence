import type { ExportFormat } from './client'

export function filteredExportFilename(filters: URLSearchParams, format: ExportFormat): string {
  const directory = filters.get('directory_url')
  if (directory) {
    try {
      const url = new URL(directory)
      const host = url.hostname.toLowerCase().replace(/^www\./, '').replace(/\.$/, '')
      if (url.protocol === 'https:' && host.length <= 240 && /^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$/.test(host)) {
        return `lead_${host}.${format}`
      }
    } catch { /* Fall back to a fixed, safe filename. */ }
  }
  return `leads-filtered.${format}`
}
