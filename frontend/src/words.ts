/** Names and phrases for things the API identifies by code. */
import type { JobState, JobSummary } from './api'

export type Tone = 'clear' | 'moving' | 'caution' | 'danger'

export const STATES: Record<JobState, { label: string; tone: Tone }> = {
  queued: { label: 'Waiting', tone: 'moving' },
  rest_sending: { label: 'Sending', tone: 'moving' },
  batch_creating: { label: 'Opening job', tone: 'moving' },
  batch_created: { label: 'Job open', tone: 'moving' },
  batch_uploaded: { label: 'Uploaded', tone: 'moving' },
  batch_starting: { label: 'Starting', tone: 'moving' },
  batch_processing: { label: 'Transcribing', tone: 'moving' },
  batch_downloading: { label: 'Fetching text', tone: 'moving' },
  completed: { label: 'Done', tone: 'clear' },
  rejected: { label: 'Rejected', tone: 'danger' },
  dead_letter: { label: 'Stopped', tone: 'danger' },
}

export const FINAL: readonly JobState[] = ['completed', 'rejected', 'dead_letter']
export const ACTIVE = (Object.keys(STATES) as JobState[]).filter((s) => !FINAL.includes(s))

export const LANGUAGES: Record<string, string> = {
  unknown: 'Detect automatically',
  'hi-IN': 'Hindi (हिन्दी)',
  'bn-IN': 'Bengali (বাংলা)',
  'ta-IN': 'Tamil (தமிழ்)',
  'te-IN': 'Telugu (తెలుగు)',
  'en-IN': 'English',
  'as-IN': 'Assamese',
  'brx-IN': 'Bodo',
  'doi-IN': 'Dogri',
  'gu-IN': 'Gujarati',
  'kn-IN': 'Kannada',
  'ks-IN': 'Kashmiri',
  'kok-IN': 'Konkani',
  'mai-IN': 'Maithili',
  'ml-IN': 'Malayalam',
  'mni-IN': 'Manipuri',
  'mr-IN': 'Marathi',
  'ne-IN': 'Nepali',
  'od-IN': 'Odia',
  'pa-IN': 'Punjabi',
  'sa-IN': 'Sanskrit',
  'sat-IN': 'Santali',
  'sd-IN': 'Sindhi',
  'ur-IN': 'Urdu',
}

export function languageOf(job: JobSummary): string {
  const code = job.detected_language ?? job.language
  if (code === 'unknown') return 'Not detected yet'
  return (LANGUAGES[code] ?? code).replace(/ \(.*/, '')
}

const PAUSE_REASONS: Record<string, string> = {
  no_credits: 'The Sarvam account has no credits left',
  spend_cap: 'The audio limit set for this service is used up',
  invalid_api_key_error: 'Sarvam does not accept the API key',
  seat_budget_exhausted_error: "This seat's Sarvam budget is used up",
}

export const pauseReason = (code: string | null) =>
  PAUSE_REASONS[code ?? ''] ?? `Sarvam refused the request (${code ?? 'no reason given'})`

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${String(count)} ${count === 1 ? one : many}`
}

export function duration(seconds: number): string {
  if (seconds < 10) return `${seconds.toFixed(1)} s`
  const total = Math.round(seconds)
  if (total < 60) return `${String(total)} s`
  const [h, m, s] = [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60]
  if (h > 0) return `${String(h)} h ${String(m)} min`
  return s > 0 ? `${String(m)} min ${String(s)} s` : `${String(m)} min`
}

export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-IN', { hour12: false })
}

export function bytes(size: number): string {
  return size < 1e6 ? `${String(Math.ceil(size / 1e3))} KB` : `${(size / 1e6).toFixed(1)} MB`
}

/** "2 retries, 1 worker lost", or null when nothing went wrong. */
export function trouble(job: JobSummary): string | null {
  const parts = [
    job.retry_count > 0 && plural(job.retry_count, 'retry', 'retries'),
    job.recovery_count > 0 && plural(job.recovery_count, 'worker lost', 'workers lost'),
    job.remote_restarts > 0 && plural(job.remote_restarts, 'restart'),
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(', ') : null
}
