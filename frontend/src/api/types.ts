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
export type Location = { country_code: string; city: string; business_count: number }
export type LocationPage = { items: Location[]; limit: number; offset: number; has_more: boolean }

export type Employee = User & {
  role: 'employee'
  is_active: boolean
  created_at: string
  last_login_at: string | null
}
export type EmployeePage = { items: Employee[]; limit: number; offset: number; has_more: boolean }
