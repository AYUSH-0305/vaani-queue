import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { api, type JobDetail, type JobEvent } from '../api'
import { Problem } from '../components/Problem'
import { StateTag } from '../components/StateTag'
import { GraphKey, TrainGraph } from '../components/TrainGraph'
import { Transcript } from '../components/Transcript'
import { callFailed } from '../graph'
import { tellStory } from '../story'
import { bytes, clock, duration, languageOf } from '../words'

export function JobPage() {
  const { id = '' } = useParams()
  const job = useQuery({
    queryKey: ['job', id],
    queryFn: () => api.job(id),
    refetchInterval: (query) => (query.state.data?.finished_at ? 10_000 : 1000),
  })
  if (job.isPending) return <p className="soft">Loading job</p>
  if (!job.data) {
    return (
      <>
        <Problem error={job.error} />
        <Link to="/">Go to jobs</Link>
      </>
    )
  }
  return <Job job={job.data} error={job.error} fetchedAt={job.dataUpdatedAt} />
}

function Job({
  job,
  error,
  fetchedAt,
}: {
  job: JobDetail
  error: Error | null
  fetchedAt: number
}) {
  const client = useQueryClient()
  const story = tellStory(job, fetchedAt)
  const retry = useMutation({
    mutationFn: () => api.retry(job.id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['job', job.id] }),
  })

  return (
    <>
      <p className="back">
        <Link to="/">All jobs</Link>
      </p>
      <h1 className="filename">{job.filename}</h1>
      <p className="story">
        <StateTag state={job.state} /> {story}
      </p>
      {error && <Problem error={error} stale />}
      {job.state === 'dead_letter' && (
        <div className="stopped">
          <p>
            {job.error_message}. The file is safe. Retry once the cause is fixed, and it carries on
            from the step where it stopped.
          </p>
          <button
            type="button"
            className="button"
            disabled={retry.isPending}
            onClick={() => {
              retry.mutate()
            }}
          >
            Retry this job
          </button>
          {retry.error && <Problem error={retry.error} />}
        </div>
      )}
      {job.state === 'rejected' && (
        <p className="stopped">
          Sarvam cannot use this file: {job.error_message}. Retrying would fail the same way, so
          upload a corrected file.
        </p>
      )}

      <section aria-labelledby="journey">
        <h2 id="journey">Journey</h2>
        <TrainGraph job={job} summary={story} />
        <GraphKey />
      </section>

      <div className="columns">
        <section aria-labelledby="transcript">
          <h2 id="transcript">Transcript</h2>
          <Transcript
            source={api.audioUrl(job.id)}
            text={job.transcript}
            placeholder={
              job.finished_at
                ? 'There is no transcript.'
                : 'The text appears here when it is ready.'
            }
            words={job.words}
            language={job.detected_language ?? job.language}
          />
        </section>
        <section aria-labelledby="facts">
          <h2 id="facts">Details</h2>
          <dl className="facts">
            <dt>Language</dt>
            <dd>{languageOf(job)}</dd>
            <dt>Audio</dt>
            <dd>
              {duration(job.duration_seconds)}, {bytes(job.size_bytes)}
            </dd>
            <dt>Sent by</dt>
            <dd>{job.route === 'rest' ? 'Single request' : 'Batch job'}</dd>
            <dt>Job id</dt>
            <dd className="code">{job.id}</dd>
            {job.sarvam_job_id && (
              <>
                <dt>Sarvam job id</dt>
                <dd className="code">{job.sarvam_job_id}</dd>
              </>
            )}
            {job.request_id && (
              <>
                <dt>Sarvam request id</dt>
                <dd className="code">{job.request_id}</dd>
              </>
            )}
          </dl>
        </section>
      </div>
      <EventLog job={job} />
    </>
  )
}

const isTrouble = (event: JobEvent) =>
  callFailed(event) ||
  ['retry', 'recovered', 'in_doubt', 'paused', 'throttled', 'manual_retry'].includes(event.kind) ||
  event.state === 'dead_letter' ||
  event.state === 'rejected'

function EventLog({ job }: { job: JobDetail }) {
  const [onlyTrouble, setOnlyTrouble] = useState(false)
  const start = Date.parse(job.created_at)
  const events = onlyTrouble ? job.events.filter(isTrouble) : job.events
  return (
    <section aria-labelledby="log">
      <div className="log-head">
        <h2 id="log">Every event</h2>
        <label className="check">
          <input
            type="checkbox"
            checked={onlyTrouble}
            onChange={(event) => {
              setOnlyTrouble(event.target.checked)
            }}
          />
          Only trouble
        </label>
      </div>
      {events.length === 0 ? (
        <p className="soft">Nothing went wrong.</p>
      ) : (
        <ol className="log">
          {events.map((event) => (
            <li key={event.id} className={isTrouble(event) ? 'trouble' : undefined}>
              <time dateTime={event.at} title={clock(event.at)}>
                +{((Date.parse(event.at) - start) / 1000).toFixed(2)} s
              </time>
              <span>{event.message}</span>
              <span className="soft">{detail(event)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function detail(event: JobEvent): string {
  const { latency_ms, attempt, delay_seconds, code } = event.data
  if (event.kind === 'call' && latency_ms !== undefined) return `${latency_ms.toFixed(0)} ms`
  if (event.kind === 'retry' && delay_seconds !== undefined) {
    return `Attempt ${String(attempt)} failed (${code ?? ''}). Next in ${duration(delay_seconds)}`
  }
  return ''
}
