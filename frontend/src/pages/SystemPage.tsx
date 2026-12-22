import type { UseQueryResult } from '@tanstack/react-query'
import { Link } from 'react-router'

import type { Budget, JobState, System } from '../api'
import { Problem } from '../components/Problem'
import { ACTIVE, clock, duration, pauseReason, STATES } from '../words'

export function SystemPage({ query }: { query: UseQueryResult<System> }) {
  const { data, error, isPending } = query
  if (isPending) return <p className="soft">Loading system state</p>
  if (!data) return <Problem error={error} />
  const active = ACTIVE.reduce((sum, state) => sum + data.counts[state], 0)
  return (
    <>
      <h1>System</h1>
      {error && <Problem error={error} stale />}
      <div className="columns even">
        <section aria-labelledby="depth">
          <h2 id="depth">Queue</h2>
          <p>
            {active === 0 ? 'The queue is empty.' : `${String(active)} in progress. `}
            {data.due_now > 0 && data.oldest_due_seconds !== null
              ? `${String(data.due_now)} due now, the oldest for ${duration(data.oldest_due_seconds)}.`
              : active > 0 && 'None are waiting for a worker.'}
          </p>
          <Depth counts={data.counts} />
          {data.counts.dead_letter > 0 && (
            <p>
              <Link to="/?view=attention">See the {data.counts.dead_letter} stopped jobs</Link>
            </p>
          )}
        </section>
        <section aria-labelledby="budget">
          <h2 id="budget">Rate limit</h2>
          {data.budgets ? (
            data.budgets.map((budget) => <BudgetMeter key={budget.bucket} budget={budget} />)
          ) : (
            <p className="bad">Redis is not answering. Calls to Sarvam wait until it is back.</p>
          )}
          <p className="soft">
            Our own count. Sarvam does not report how much of the limit is left.
          </p>
          <h2>Audio sent to Sarvam</h2>
          <p>
            {data.mode === 'mock'
              ? 'None. Mock mode never contacts Sarvam.'
              : `${data.real_minutes_used.toFixed(1)} of ${String(data.real_minutes_cap)} minutes allowed.`}
          </p>
        </section>
      </div>
      <section aria-labelledby="latency">
        <h2 id="latency">Calls in the last hour{data.mode === 'mock' && ', to the mock server'}</h2>
        {data.latency.length === 0 ? (
          <p className="soft">No calls in the last hour.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Call</th>
                <th scope="col" className="number">
                  Count
                </th>
                <th scope="col" className="number">
                  Failed
                </th>
                <th scope="col" className="number">
                  Median
                </th>
                <th scope="col" className="number">
                  95th percentile
                </th>
              </tr>
            </thead>
            <tbody>
              {data.latency.map((row) => (
                <tr key={row.endpoint}>
                  <th scope="row">{row.endpoint.replace('_', ' ')}</th>
                  <td className="number">{row.calls}</td>
                  <td className="number">{row.errors}</td>
                  <td className="number">{row.p50_ms.toFixed(0)} ms</td>
                  <td className="number">{row.p95_ms.toFixed(0)} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section aria-labelledby="alerts">
        <h2 id="alerts">Alerts</h2>
        {data.alerts.length === 0 ? (
          <p className="soft">The queue has never been paused.</p>
        ) : (
          <ul className="alerts">
            {data.alerts.map((alert) => (
              <li key={alert.raised_at}>
                <time dateTime={alert.raised_at}>{clock(alert.raised_at)}</time>{' '}
                {pauseReason(alert.reason)}.{' '}
                {alert.resolved_at ? (
                  <span className="soft">Resumed at {clock(alert.resolved_at)}.</span>
                ) : (
                  <strong className="bad">Still paused.</strong>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  )
}

function Depth({ counts }: { counts: Record<JobState, number> }) {
  const most = Math.max(1, ...Object.values(counts))
  return (
    <table className="depth">
      <tbody>
        {(Object.keys(STATES) as JobState[]).map((state) => (
          <tr key={state}>
            <th scope="row">{STATES[state].label}</th>
            <td className="bar" aria-hidden="true">
              <span
                className={STATES[state].tone}
                style={{ width: `${String((counts[state] / most) * 100)}%` }}
              />
            </td>
            <td className="number">{counts[state]}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function BudgetMeter({ budget }: { budget: Budget }) {
  const name = budget.bucket === 'rest' ? 'Single requests' : 'Batch calls'
  const left = Math.floor(budget.available)
  return (
    <div className="budget">
      <p>
        <strong>{name}</strong> {budget.per_minute} a minute
      </p>
      <div
        className="meter"
        role="meter"
        aria-label={`${name}: calls available now`}
        aria-valuemin={0}
        aria-valuemax={budget.burst}
        aria-valuenow={left}
      >
        <span style={{ width: `${String((budget.available / budget.burst) * 100)}%` }} />
      </div>
      <p>
        {budget.blocked_seconds > 0
          ? `Holding all calls for ${duration(budget.blocked_seconds)} because Sarvam said to slow down`
          : `${String(left)} of ${String(budget.burst)} calls available now`}
      </p>
    </div>
  )
}
