export type JobState =
  | 'queued'
  | 'rest_sending'
  | 'batch_creating'
  | 'batch_created'
  | 'batch_uploaded'
  | 'batch_starting'
  | 'batch_processing'
  | 'batch_downloading'
  | 'completed'
  | 'rejected'
  | 'dead_letter'

export interface JobSummary {
  id: string
  filename: string
  language: string
  detected_language: string | null
  route: 'rest' | 'batch'
  state: JobState
  duration_seconds: number
  size_bytes: number
  retry_count: number
  recovery_count: number
  remote_restarts: number
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
}

export type EventKind =
  | 'transition'
  | 'call'
  | 'retry'
  | 'throttled'
  | 'in_doubt'
  | 'recovered'
  | 'webhook'
  | 'paused'
  | 'manual_retry'

export interface JobEvent {
  id: number
  at: string
  kind: EventKind
  state: JobState
  message: string
  data: {
    endpoint?: string
    status?: number | null
    latency_ms?: number
    code?: string
    attempt?: number
    delay_seconds?: number
  }
}

export interface Pause {
  reason: string
  detail: string
  raised_at: string
  resolved_at: string | null
}

export interface Word {
  text: string
  start: number | null
  end: number | null
}

export interface JobDetail extends JobSummary {
  mime_type: string
  sarvam_job_id: string | null
  request_id: string | null
  next_run_at: string
  transcript: string | null
  words: Word[] | null
  events: JobEvent[]
  pauses: Pause[]
}

export interface JobList {
  items: JobSummary[]
  total: number
  counts: Record<JobState, number>
}

export interface Budget {
  bucket: 'rest' | 'batch'
  per_minute: number
  burst: number
  available: number
  blocked_seconds: number
}

export interface Latency {
  endpoint: string
  calls: number
  errors: number
  p50_ms: number
  p95_ms: number
}

export interface System {
  mode: 'mock' | 'real'
  paused: boolean
  pause_reason: string | null
  pause_detail: string | null
  paused_at: string | null
  counts: Record<JobState, number>
  due_now: number
  oldest_due_seconds: number | null
  budgets: Budget[] | null
  latency: Latency[]
  real_minutes_used: number
  real_minutes_cap: number
  alerts: Pause[]
}

export interface Faults {
  rate_limited: number
  retry_after_seconds: number | null
  overloaded: number
  no_credits: boolean
  slow: number
  slow_seconds: number
  slow_only: string | null
  webhook_missing: number
  webhook_duplicate: number
  webhook_out_of_order: number
  webhook_late: number
  webhook_late_seconds: number
  job_fails: number
  rest_seconds: number
  processing_seconds: number
}

export interface FaultState {
  faults: Faults
  crash_points: string[]
  armed: string[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, init)
  } catch {
    throw new Error('The service is not answering')
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
    throw new Error(
      typeof detail === 'string' ? detail : `The service answered ${String(response.status)}`,
    )
  }
  return (await response.json()) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  jobs: (query: string) => request<JobList>(`/jobs?${query}`),
  job: (id: string) => request<JobDetail>(`/jobs/${id}`),
  audioUrl: (id: string) => `/jobs/${id}/audio`,
  retry: (id: string) => request<JobSummary>(`/jobs/${id}/retry`, { method: 'POST' }),
  upload: (file: File, language: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('language', language)
    return request<JobSummary & { deduplicated: boolean }>('/jobs', { method: 'POST', body: form })
  },
  system: () => request<System>('/system'),
  resume: () => request<{ resumed: boolean }>('/system/resume', { method: 'POST' }),
  faults: () => request<FaultState>('/mock/faults'),
  setFaults: (faults: Faults) => request<Faults>('/mock/faults', json('PUT', faults)),
  crash: (point: string) => request<{ armed: string }>('/mock/crash', json('POST', { point })),
}
