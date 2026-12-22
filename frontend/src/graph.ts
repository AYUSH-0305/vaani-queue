/**
 * Turns a job's events into a train graph: time across, states down, the job as a line.
 * Pure functions only; TrainGraph.tsx draws the result.
 */
import type { JobDetail, JobEvent, JobState } from './api'

const REST: JobState[] = ['queued', 'rest_sending', 'completed']
const BATCH: JobState[] = [
  'queued',
  'batch_creating',
  'batch_created',
  'batch_uploaded',
  'batch_starting',
  'batch_processing',
  'batch_downloading',
  'completed',
]

/** move: a call in progress. hold: waiting normally. The rest are kinds of trouble. */
export type SegmentKind = 'move' | 'hold' | 'retry' | 'throttled' | 'lost' | 'stopped'

export interface Segment {
  kind: SegmentKind
  from: number
  to: number
  fromRow: number
  toRow: number
}

export interface Mark {
  kind: 'failed_call' | 'webhook' | 'recovered' | 'end_done' | 'end_failed'
  at: number
  row: number
  label: string
}

export interface Graph {
  stations: JobState[]
  segments: Segment[]
  marks: Mark[]
  pauses: { from: number; to: number }[]
  /** Seconds since the job was created. */
  end: number
  running: boolean
}

const WAIT_AFTER: Partial<Record<JobEvent['kind'], SegmentKind>> = {
  retry: 'retry',
  throttled: 'throttled',
}

export const callFailed = (event: JobEvent) =>
  event.kind === 'call' && (event.data.status == null || event.data.status >= 400)

export function buildGraph(job: JobDetail, now: number): Graph {
  const start = Date.parse(job.created_at)
  const since = (iso: string) => Math.max(0, (Date.parse(iso) - start) / 1000)
  const stations = job.route === 'rest' ? REST : BATCH
  const running = job.finished_at === null
  const segments: Segment[] = []
  const marks: Mark[] = []

  let row = 0
  let time = 0
  let waiting: SegmentKind = 'hold'

  const draw = (kind: SegmentKind, to: number, toRow = row) => {
    if (to > time || toRow !== row) {
      segments.push({ kind, from: time, to: Math.max(to, time), fromRow: row, toRow })
    }
    time = Math.max(time, to)
    row = toRow
  }

  for (const event of job.events) {
    const at = since(event.at)
    // Webhooks arrive from outside. They say nothing about what the job's worker was doing.
    if (event.kind === 'webhook') {
      marks.push({ kind: 'webhook', at, row: stations.length - 1, label: event.message })
      continue
    }
    if (event.kind === 'recovered') {
      draw('lost', at)
      marks.push({ kind: 'recovered', at, row, label: event.message })
    } else if (event.kind === 'call') {
      draw(waiting, at - (event.data.latency_ms ?? 0) / 1000)
      if (callFailed(event)) {
        draw('hold', at)
        marks.push({ kind: 'failed_call', at, row, label: event.message })
      }
      // A call that worked is left undrawn: the transition after it draws the slope.
    } else if (event.kind === 'transition') {
      const next = stations.indexOf(event.state)
      if (next >= 0) draw(waiting === 'hold' ? 'move' : waiting, at, next)
      else draw('hold', at)
      if (event.state === 'completed') {
        marks.push({ kind: 'end_done', at, row, label: event.message })
      } else if (next < 0) {
        marks.push({ kind: 'end_failed', at, row, label: event.message })
      }
    } else if (event.kind === 'manual_retry') {
      draw('stopped', at)
    } else {
      draw(waiting, at)
    }
    waiting = WAIT_AFTER[event.kind] ?? 'hold'
  }

  const end = running ? Math.max(time, (now - start) / 1000) : time
  if (running) draw(waiting, end)

  const pauses = job.pauses
    .map((pause) => ({
      from: since(pause.raised_at),
      to: pause.resolved_at ? Math.min(since(pause.resolved_at), end) : end,
    }))
    .filter((pause) => pause.to > pause.from)

  return { stations, segments, marks, pauses, end: Math.max(end, 0.5), running }
}

/**
 * Time axis. A job can sit stopped overnight before someone retries it, which would squash
 * everything else, so long stopped stretches are cut to a fixed share of the width.
 */
export function buildScale(graph: Graph, width: number): (time: number) => number {
  const cutTo = graph.end * 0.02
  const cuts = graph.segments.filter((s) => s.kind === 'stopped' && s.to - s.from > graph.end * 0.3)
  const shorten = (time: number) =>
    cuts.reduce((sum, cut) => {
      if (time <= cut.from) return sum
      const inside = Math.min(time, cut.to) - cut.from
      return sum - inside + (inside / (cut.to - cut.from)) * cutTo
    }, time)
  const total = shorten(graph.end)
  return (time) => (shorten(time) / total) * width
}

export function ticks(graph: Graph, scale: (time: number) => number, minGap: number): number[] {
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600, 7200, 21600]
  const spacing = (step: number) => scale(Math.min(step, graph.end)) - scale(0)
  const step = steps.find((s) => spacing(s) >= minGap || s >= graph.end) ?? 86400
  const result: number[] = []
  let last = -Infinity
  for (let time = 0; time <= graph.end; time += step) {
    const x = scale(time)
    if (x - last >= minGap * 0.9) {
      result.push(Number(time.toFixed(3)))
      last = x
    }
    if (result.length > 100) break
  }
  return result
}
