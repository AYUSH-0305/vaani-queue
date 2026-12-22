import type { JobDetail } from './api'
import { callFailed } from './graph'
import { duration, plural, STATES } from './words'

/** One sentence that says how the job went. Also the graph's text alternative. */
export function tellStory(job: JobDetail, now: number): string {
  const end = job.finished_at ? Date.parse(job.finished_at) : now
  const took = duration(Math.max(0, end - Date.parse(job.created_at)) / 1000)
  const opening =
    job.state === 'completed'
      ? `Took ${took}.`
      : job.finished_at
        ? `${STATES[job.state].label} after ${took}.`
        : `${took} so far.`

  const failed = job.events.filter(callFailed).length
  const waited = job.events
    .filter((event) => event.kind === 'retry')
    .reduce((sum, event) => sum + (event.data.delay_seconds ?? 0), 0)
  const trouble = [
    failed > 0 && `${plural(failed, 'call')} to Sarvam failed`,
    job.retry_count > 0 &&
      `it waited ${duration(waited)} across ${plural(job.retry_count, 'retry', 'retries')}`,
    job.recovery_count > 0 && `${plural(job.recovery_count, 'worker')} died and another took over`,
    job.remote_restarts > 0 && `${plural(job.remote_restarts, 'Sarvam job')} had to be replaced`,
    job.pauses.length > 0 &&
      (!job.finished_at && job.pauses.some((pause) => pause.resolved_at === null)
        ? 'the queue is paused'
        : 'the queue was paused for part of the time'),
  ].filter((part): part is string => part !== false)

  if (trouble.length === 0) return `${opening} Nothing went wrong.`
  const list = new Intl.ListFormat('en', { type: 'conjunction' }).format(trouble)
  return `${opening} ${list.charAt(0).toUpperCase()}${list.slice(1)}.`
}
