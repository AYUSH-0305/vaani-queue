import { describe, expect, it } from 'vitest'

import type { JobDetail, JobEvent } from './api'
import { buildGraph, buildScale, ticks } from './graph'
import { tellStory } from './story'

const START = Date.parse('2026-01-01T00:00:00Z')
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString()

let id = 0
const event = (
  seconds: number,
  kind: JobEvent['kind'],
  state: JobEvent['state'],
  data: JobEvent['data'] = {},
): JobEvent => ({ id: id++, at: at(seconds), kind, state, message: kind, data })

const job = (events: JobEvent[], extra: Partial<JobDetail> = {}): JobDetail => ({
  id: 'x',
  filename: 'x.wav',
  language: 'hi-IN',
  detected_language: null,
  route: 'rest',
  state: 'completed',
  duration_seconds: 2,
  size_bytes: 1,
  retry_count: 0,
  recovery_count: 0,
  remote_restarts: 0,
  error_code: null,
  error_message: null,
  created_at: at(0),
  updated_at: at(0),
  finished_at: at(10),
  mime_type: 'audio/wav',
  sarvam_job_id: null,
  request_id: null,
  next_run_at: at(0),
  transcript: '',
  words: null,
  events,
  pauses: [],
  ...extra,
})

const kinds = (events: JobEvent[], extra?: Partial<JobDetail>) =>
  buildGraph(job(events, extra), START + 20_000).segments.map((s) => [s.kind, s.from, s.to])

describe('buildGraph', () => {
  it('slopes during a call and is flat before it', () => {
    expect(
      kinds([
        event(0, 'transition', 'queued'),
        event(1, 'transition', 'rest_sending'),
        event(4, 'call', 'rest_sending', { status: 200, latency_ms: 2000 }),
        event(4, 'transition', 'completed'),
      ]),
    ).toEqual([
      ['move', 0, 1],
      ['hold', 1, 2],
      ['move', 2, 4],
    ])
  })

  it('shows a retry wait from the failure to the next attempt', () => {
    const graph = buildGraph(
      job([
        event(0, 'transition', 'rest_sending'),
        event(1, 'call', 'rest_sending', { status: 503, latency_ms: 1000 }),
        event(1, 'retry', 'rest_sending', { delay_seconds: 3 }),
        event(5, 'call', 'rest_sending', { status: 200, latency_ms: 1000 }),
        event(5, 'transition', 'completed'),
      ]),
      START,
    )
    expect(graph.segments.find((s) => s.kind === 'retry')).toMatchObject({ from: 1, to: 4 })
    expect(graph.marks.map((m) => m.kind)).toEqual(['failed_call', 'end_done'])
  })

  it('breaks the line between the last sign of life and the takeover', () => {
    expect(
      kinds([
        event(0, 'transition', 'rest_sending'),
        event(6, 'recovered', 'rest_sending'),
        event(7, 'transition', 'completed'),
      ]),
    ).toContainEqual(['lost', 0, 6])
  })

  it('does not let a webhook change the line', () => {
    const base = [event(0, 'transition', 'rest_sending'), event(7, 'transition', 'completed')]
    const [first, last] = base as [JobEvent, JobEvent]
    expect(kinds([first, event(3, 'webhook', 'rest_sending'), last])).toEqual(kinds(base))
  })

  it('continues to now while the job is running', () => {
    const graph = buildGraph(
      job([event(0, 'transition', 'rest_sending')], { finished_at: null, state: 'rest_sending' }),
      START + 20_000,
    )
    expect(graph.end).toBe(20)
    expect(graph.segments.at(-1)?.to).toBe(20)
  })

  it('keeps a pause that is still open', () => {
    const pause = { reason: 'no_credits', detail: '', raised_at: at(5), resolved_at: null }
    const graph = buildGraph(
      job([event(0, 'transition', 'queued')], { finished_at: null, pauses: [pause] }),
      START + 20_000,
    )
    expect(graph.pauses).toEqual([{ from: 5, to: 20 }])
  })
})

describe('buildScale', () => {
  it('shortens a long stop so the rest stays readable', () => {
    const graph = buildGraph(
      job(
        [
          event(0, 'transition', 'rest_sending'),
          event(10, 'transition', 'dead_letter'),
          event(10_000, 'manual_retry', 'rest_sending'),
          event(10_010, 'transition', 'completed'),
        ],
        { finished_at: at(10_010) },
      ),
      START,
    )
    const scale = buildScale(graph, 1000)
    expect(scale(0)).toBe(0)
    expect(scale(10_010)).toBeCloseTo(1000)
    expect(scale(5000)).toBeGreaterThan(scale(10))
    const marks = ticks(graph, scale, 64)
    expect(marks.length).toBeLessThan(20)
  })
})

describe('tellStory', () => {
  it('says so when nothing went wrong', () => {
    expect(tellStory(job([]), START)).toBe('Took 10 s. Nothing went wrong.')
  })

  it('says that a running job is held by a pause', () => {
    const pause = { reason: 'no_credits', detail: '', raised_at: at(1), resolved_at: null }
    const running = job([], { finished_at: null, state: 'rest_sending', pauses: [pause] })
    expect(tellStory(running, START + 5000)).toBe('5.0 s so far. The queue is paused.')
  })

  it('lists what went wrong', () => {
    const story = tellStory(
      job(
        [
          event(1, 'call', 'rest_sending', { status: 429 }),
          event(1, 'retry', 'rest_sending', { delay_seconds: 2 }),
        ],
        { retry_count: 1, recovery_count: 1 },
      ),
      START,
    )
    expect(story).toBe(
      'Took 10 s. 1 call to Sarvam failed, it waited 2.0 s across 1 retry, and 1 worker died and another took over.',
    )
  })
})
