import { describe, expect, it } from 'vitest'
import { filteredExportFilename } from './exportFilename'

describe('filtered export filenames', () => {
  it.each([
    ['https://natta.org.np/members/', 'natta.org.np'],
    ['https://www.profit.uk.com/profit-members/list-of-profit-members/', 'profit.uk.com'],
    ['https://www.pata.org/member-listing-industry', 'pata.org'],
    ['https://www.cato.travel/our-members', 'cato.travel'],
    ['https://WWW.Example.org/list?x=1#section', 'example.org'],
  ])('names both formats for %s', (url, domain) => {
    const params = new URLSearchParams({ directory_url: url })
    expect(filteredExportFilename(params, 'xlsx')).toBe(`lead_${domain}.xlsx`)
    expect(filteredExportFilename(params, 'csv')).toBe(`lead_${domain}.csv`)
  })
  it.each(['not a URL', 'file:///etc/passwd', 'https://[::1]/'])('uses a safe fallback for %s', url => {
    expect(filteredExportFilename(new URLSearchParams({ directory_url: url }), 'csv')).toBe('leads-filtered.csv')
  })
  it('preserves location export naming', () => {
    expect(filteredExportFilename(new URLSearchParams({ country_code: 'NP' }), 'xlsx')).toBe('leads-filtered.xlsx')
  })
})
