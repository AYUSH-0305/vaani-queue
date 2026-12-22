import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId } from 'react'

import { api, type Faults, type JobState } from '../api'
import { Problem } from '../components/Problem'
import { STATES } from '../words'

const RATES: { name: keyof Faults; label: string; help: string }[] = [
  {
    name: 'rate_limited',
    label: 'Rate limited (429)',
    help: 'Every worker backs off together, for as long as Sarvam asked.',
  },
  { name: 'overloaded', label: 'Overloaded (503)', help: 'Retried with growing, random waits.' },
  {
    name: 'slow',
    label: 'Slow answers',
    help: 'Answers take longer. The worker keeps its hold on the job meanwhile.',
  },
  {
    name: 'job_fails',
    label: 'Batch job fails',
    help: 'Applies to jobs opened from now on. A new Sarvam job replaces the failed one.',
  },
  {
    name: 'webhook_missing',
    label: 'Webhook never arrives',
    help: 'Polling notices that the job is finished.',
  },
  {
    name: 'webhook_duplicate',
    label: 'Webhook arrives twice',
    help: 'The second changes nothing.',
  },
  {
    name: 'webhook_out_of_order',
    label: 'Old webhook arrives last',
    help: 'A stale "Running" after "Completed" changes nothing.',
  },
  { name: 'webhook_late', label: 'Webhook is late', help: 'Polling usually gets there first.' },
]

const HEALTHY: Partial<Faults> = {
  ...Object.fromEntries(RATES.map(({ name }) => [name, 0])),
  no_credits: false,
}

export function FaultsPage() {
  const client = useQueryClient()
  const query = useQuery({ queryKey: ['faults'], queryFn: api.faults, refetchInterval: 1500 })
  const refresh = () => client.invalidateQueries({ queryKey: ['faults'] })
  const save = useMutation({ mutationFn: api.setFaults, onSuccess: refresh })
  const crash = useMutation({ mutationFn: api.crash, onSuccess: refresh })
  const crashId = useId()

  if (query.isPending) return <p className="soft">Loading faults</p>
  if (!query.data) return <Problem error={query.error} />
  const { crash_points, armed } = query.data
  // Show the choice at once. If saving fails, the control falls back to what the server has.
  const faults = { ...query.data.faults, ...(save.isPending && save.variables) }
  const set = (change: Partial<Faults>) => {
    save.mutate({ ...faults, ...change })
  }
  const anyFault = faults.no_credits || RATES.some(({ name }) => Number(faults[name]) > 0)

  return (
    <>
      <h1>Faults</h1>
      <p className="lead">
        Break the mock Sarvam server or a worker, then add a file and open its job to watch it
        recover. Nothing here touches the real API.
      </p>
      {(query.error ?? save.error ?? crash.error) && (
        <Problem error={(query.error ?? save.error ?? crash.error) as Error} />
      )}
      <section aria-labelledby="sarvam-faults">
        <div className="log-head">
          <h2 id="sarvam-faults">Sarvam</h2>
          <button
            type="button"
            disabled={!anyFault}
            onClick={() => {
              set(HEALTHY)
            }}
          >
            Clear all faults
          </button>
        </div>
        <div className="faults">
          {RATES.map(({ name, label, help }) => (
            <Rate
              key={name}
              label={label}
              help={help}
              value={Number(faults[name])}
              onChange={(value) => {
                set({ [name]: value })
              }}
            />
          ))}
          <label className="check wide">
            <input
              type="checkbox"
              checked={faults.no_credits}
              onChange={(event) => {
                set({ no_credits: event.target.checked })
              }}
            />
            <span>
              <strong>Account has no credits (402)</strong>
              <span className="soft">
                Pauses the whole queue. Turn this off, then resume the queue from the banner.
              </span>
            </span>
          </label>
        </div>
      </section>
      <section aria-labelledby="worker-faults">
        <h2 id="worker-faults">Worker</h2>
        <form
          className="crash"
          onSubmit={(event) => {
            event.preventDefault()
            const point = new FormData(event.currentTarget).get('point')
            if (typeof point === 'string') crash.mutate(point)
          }}
        >
          <label htmlFor={crashId}>Kill the next worker that reaches</label>
          <select id={crashId} name="point" defaultValue="batch_starting:after">
            {crash_points.map((point) => (
              <option key={point} value={point}>
                {describePoint(point)}
              </option>
            ))}
          </select>
          <button type="submit" className="button">
            Set the trap
          </button>
        </form>
        <p aria-live="polite">
          {armed.length > 0
            ? `Waiting to kill a worker at: ${armed.map(describePoint).join('; ')}.`
            : 'No trap is set.'}
        </p>
      </section>
    </>
  )
}

function describePoint(point: string): string {
  const [state, moment] = point.split(':') as [JobState, string]
  const when = moment === 'before' ? 'before the call' : 'after the call, before saving the answer'
  return `${STATES[state].label}, ${when}`
}

interface RateProps {
  label: string
  help: string
  value: number
  onChange: (value: number) => void
}

const CHOICES = [
  [0, 'Never'],
  [0.3, 'Sometimes'],
  [0.7, 'Often'],
  [1, 'Always'],
] as const

function Rate({ label, help, value, onChange }: RateProps) {
  return (
    <fieldset className={value > 0 ? 'rate on' : 'rate'}>
      <legend>{label}</legend>
      <p className="soft">{help}</p>
      <div className="choices">
        {CHOICES.map(([amount, name]) => (
          <label key={amount}>
            <input
              type="radio"
              name={label}
              checked={value === amount}
              onChange={() => {
                onChange(amount)
              }}
            />
            {name}
          </label>
        ))}
      </div>
    </fieldset>
  )
}
