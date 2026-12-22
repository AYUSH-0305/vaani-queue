import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'

import { api, type JobState } from '../api'
import { Problem } from '../components/Problem'
import { StateTag } from '../components/StateTag'
import { Upload } from '../components/Upload'
import { ACTIVE, clock, duration, languageOf, LANGUAGES, trouble } from '../words'

const PAGE = 50

const VIEWS: Record<string, { label: string; states: JobState[] }> = {
  all: { label: 'All', states: [] },
  active: { label: 'In progress', states: ACTIVE },
  attention: { label: 'Needs attention', states: ['dead_letter', 'rejected'] },
  done: { label: 'Done', states: ['completed'] },
}

export function JobsPage() {
  const [params, setParams] = useSearchParams()
  const view = params.get('view') ?? 'all'
  const route = params.get('route') ?? ''
  const language = params.get('language') ?? ''
  const search = params.get('q') ?? ''
  const page = Math.max(0, Number(params.get('page') ?? 0) || 0)

  const query = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE) })
  for (const state of VIEWS[view]?.states ?? []) query.append('state', state)
  if (route) query.set('route', route)
  if (language) query.set('language', language)
  if (search) query.set('q', search)

  const jobs = useQuery({
    queryKey: ['jobs', query.toString()],
    queryFn: () => api.jobs(query.toString()),
    refetchInterval: 1500,
    placeholderData: keepPreviousData,
  })

  const change = (name: string, value: string) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current)
        if (value) next.set(name, value)
        else next.delete(name)
        if (name !== 'page') next.delete('page')
        return next
      },
      { replace: true },
    )
  }

  const counts = jobs.data?.counts
  const countOf = (states: JobState[]) => {
    if (!counts) return null
    const list = states.length > 0 ? states : (Object.keys(counts) as JobState[])
    return list.reduce((sum, state) => sum + counts[state], 0)
  }
  const filtered = view !== 'all' || route !== '' || language !== '' || search !== ''

  return (
    <>
      <h1>Jobs</h1>
      <Upload />
      <div className="filters">
        <div role="group" aria-label="Filter by state" className="views">
          {Object.entries(VIEWS).map(([key, { label, states }]) => (
            <button
              key={key}
              type="button"
              aria-pressed={view === key}
              onClick={() => {
                change('view', key === 'all' ? '' : key)
              }}
            >
              {label} <span className="count">{countOf(states)}</span>
            </button>
          ))}
        </div>
        <label>
          <span>File name</span>
          <input
            type="search"
            value={search}
            onChange={(event) => {
              change('q', event.target.value)
            }}
          />
        </label>
        <label>
          <span>Sent by</span>
          <select
            value={route}
            onChange={(event) => {
              change('route', event.target.value)
            }}
          >
            <option value="">Either way</option>
            <option value="rest">Single request</option>
            <option value="batch">Batch job</option>
          </select>
        </label>
        <label>
          <span>Language</span>
          <select
            value={language}
            onChange={(event) => {
              change('language', event.target.value)
            }}
          >
            <option value="">Any</option>
            {Object.entries(LANGUAGES)
              .filter(([code]) => code !== 'unknown')
              .map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
          </select>
        </label>
      </div>
      {jobs.error && <Problem error={jobs.error} stale={jobs.data !== undefined} />}
      {jobs.isPending && <p className="soft">Loading jobs</p>}
      {jobs.data && jobs.data.items.length === 0 && (
        <p className="empty">
          {filtered
            ? 'No jobs match these filters.'
            : 'No jobs yet. Choose an audio file above to make the first one.'}
        </p>
      )}
      {jobs.data && jobs.data.items.length > 0 && (
        <table className="jobs">
          <thead>
            <tr>
              <th scope="col">File</th>
              <th scope="col">State</th>
              <th scope="col">Language</th>
              <th scope="col" className="number">
                Audio
              </th>
              <th scope="col">Trouble</th>
              <th scope="col" className="number">
                Added
              </th>
              <th scope="col" className="number">
                Took
              </th>
            </tr>
          </thead>
          <tbody>
            {jobs.data.items.map((job) => (
              <tr key={job.id}>
                <td className="file">
                  <Link to={`/jobs/${job.id}`} title={job.filename}>
                    {job.filename}
                  </Link>
                </td>
                <td className="state-cell">
                  <StateTag state={job.state} />
                </td>
                <td data-label="Language">{languageOf(job)}</td>
                <td data-label="Audio" className="number">
                  {duration(job.duration_seconds)}
                </td>
                <td data-label="Trouble">{trouble(job) ?? <span className="soft">None</span>}</td>
                <td data-label="Added" className="number">
                  {clock(job.created_at)}
                </td>
                <td data-label="Took" className="number">
                  {job.finished_at
                    ? duration((Date.parse(job.finished_at) - Date.parse(job.created_at)) / 1000)
                    : ''}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {jobs.data && jobs.data.total > PAGE && (
        <nav className="pages" aria-label="Pages">
          <button
            type="button"
            disabled={page === 0}
            onClick={() => {
              change('page', String(page - 1))
            }}
          >
            Newer
          </button>
          <span>
            {page * PAGE + 1} to {Math.min(jobs.data.total, (page + 1) * PAGE)} of {jobs.data.total}
          </span>
          <button
            type="button"
            disabled={(page + 1) * PAGE >= jobs.data.total}
            onClick={() => {
              change('page', String(page + 1))
            }}
          >
            Older
          </button>
        </nav>
      )}
    </>
  )
}
