export type User = {
  id: string
  username: string
  display_name: string
  role: 'admin' | 'employee'
  must_change_password: boolean
}

export type JobStatus = 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'cancelled'
export type Job = {
  id: string
  query_id: string
  country_code: string | null
  city: string | null
  query: string | null
  discovery_type?: 'business_search' | 'website_directory'
  directory_url?: string | null
  max_results: number
  status: JobStatus
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  reported_credits: number | null
  unknown_credit_responses: number | null
  result_count: number
  failure_count: number
  directory_diagnostics?: {
    failure_code?: string | null
    failure_message?: string | null
    total_discovered?: number | null
    total_processed?: number | null
    businesses_with_email?: number | null
    businesses_with_phone?: number | null
    businesses_with_website?: number | null
    businesses_with_address?: number | null
    incomplete_contacts?: number | null
    no_contacts?: number | null
    no_website?: number | null
    ambiguous_matches?: number | null
    warning_count?: number | null
    listing_pages_fetched?: number | null
    profiles_attempted?: number | null
    profiles_unmatched?: number | null
    profiles_unavailable?: number | null
    profiles_not_attempted?: number | null
    retry_requests?: number | null
  } | null
  progress?: {
    stage: 'searching' | 'processing' | 'saving'
    processed: number
    total: number | null
    website_failures: number
    processing_failures: number
    email_count: number
    phone_count: number
    updated_at: string
  } | null
}
export type JobPage = { items: Job[]; limit: number; offset: number; has_more: boolean }

export type Country = { code: string; name: string }
export type SearchInput = { country_code: string; city: string; query: string; max_results: number }
export type SearchCheck = { exists: boolean; active_job: boolean; refetch_allowed: boolean; latest_job: Job | null }
export type BatchJobItem = {
  country_code: string
  country_name: string
  outcome: 'queued' | 'skipped'
  message: string | null
  job: Job | null
}
export type BatchJobResponse = { items: BatchJobItem[] }
export type BatchCityJobItem = { city: string; outcome: 'queued' | 'skipped'; message: string | null; job: Job | null }
export type BatchCityJobResponse = { items: BatchCityJobItem[] }
export type Location = { country_code: string; city: string; business_count: number }
export type LocationPage = { items: Location[]; limit: number; offset: number; has_more: boolean }
export type CountryExportCount = { country_code: string; business_count: number }
export type LeadGroup = { id: string; name: string; description: string | null; created_by: string; created_at: string; updated_at: string; business_count: number }
export type LeadGroupPage = { items: LeadGroup[]; limit: number; offset: number; has_more: boolean }
export type LeadGroupMember = { id: string; name: string; website: string | null; city: string | null; country_code: string | null }
export type LeadGroupMembers = { items: LeadGroupMember[]; limit: number; offset: number; has_more: boolean }
export type StoredBusiness = { id: string; name: string; website: string | null; city: string | null; country_code: string | null }
export type StoredBusinessPage = { items: StoredBusiness[]; limit: number; offset: number; has_more: boolean }

export type Employee = User & {
  role: 'employee'
  is_active: boolean
  created_at: string
  last_login_at: string | null
}
export type EmployeePage = { items: Employee[]; limit: number; offset: number; has_more: boolean }
