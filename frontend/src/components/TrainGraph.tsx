import { useEffect, useRef, useState } from 'react'

import type { JobDetail } from '../api'
import { buildGraph, buildScale, type Mark, ticks } from '../graph'
import { duration, STATES } from '../words'

const ROW = 34
const TOP = 14
const LABELS = 104
const RIGHT = 18
/** Narrower than this, an eventful graph is unreadable and scrolls sideways instead. */
const MIN_WIDTH = 560
const MIN_WIDTH_SIMPLE = 320
const SIMPLE_SEGMENTS = 6

export function TrainGraph({ job, summary }: { job: JobDetail; summary: string }) {
  const holder = useRef<HTMLDivElement>(null)
  const [available, setAvailable] = useState(MIN_WIDTH)
  const [now, setNow] = useState(() => Date.now())
  const running = job.finished_at === null

  useEffect(() => {
    const element = holder.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setAvailable(Math.floor(entry.contentRect.width))
    })
    observer.observe(element)
    return () => {
      observer.disconnect()
    }
  }, [])

  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => {
      setNow(Date.now())
    }, 500)
    return () => {
      clearInterval(timer)
    }
  }, [running])

  const graph = buildGraph(job, now)
  const simple = graph.segments.length <= SIMPLE_SEGMENTS
  const width = Math.max(simple ? MIN_WIDTH_SIMPLE : MIN_WIDTH, available)
  const scale = buildScale(graph, width - LABELS - RIGHT)
  const x = (time: number) => LABELS + scale(time)
  const y = (row: number) => TOP + row * ROW
  const bottom = y(graph.stations.length - 1)
  const height = bottom + 46
  const last = graph.segments.at(-1)

  return (
    <div className="graph-scroll" ref={holder} tabIndex={0} role="group" aria-label="Job graph">
      <svg width={width} height={height} role="img" aria-label={summary} className="graph">
        <defs>
          <pattern id="paused" width="7" height="7" patternUnits="userSpaceOnUse">
            <path d="M0 7L7 0" className="hatch" />
          </pattern>
        </defs>

        {graph.pauses.map((pause) => (
          <g key={pause.from}>
            <rect
              x={x(pause.from)}
              y={0}
              width={Math.max(3, x(pause.to) - x(pause.from))}
              height={bottom + TOP}
              className="pause-band"
            />
            <rect
              x={x(pause.from)}
              y={0}
              width={Math.max(3, x(pause.to) - x(pause.from))}
              height={bottom + TOP}
              fill="url(#paused)"
            />
          </g>
        ))}

        {graph.stations.map((station, row) => (
          <g key={station}>
            <line x1={LABELS} x2={width - RIGHT} y1={y(row)} y2={y(row)} className="station" />
            <text x={LABELS - 10} y={y(row) + 4} textAnchor="end" className="station-name">
              {STATES[station].label}
            </text>
          </g>
        ))}
        {ticks(graph, scale, 64).map((time) => (
          <g key={time}>
            <line x1={x(time)} x2={x(time)} y1={TOP} y2={bottom} className="tick" />
            <text x={x(time)} y={bottom + 36} textAnchor="middle" className="tick-name">
              {time === 0 ? '0' : duration(time)}
            </text>
          </g>
        ))}

        {graph.segments.map((s, index) => (
          <g key={index} className={`segment ${s.kind}`}>
            {s.kind === 'retry' && (
              <rect
                x={x(s.from)}
                y={y(s.fromRow) - 5}
                width={Math.max(2, x(s.to) - x(s.from))}
                height={10}
              />
            )}
            {s.kind !== 'lost' && (
              <line x1={x(s.from)} x2={x(s.to)} y1={y(s.fromRow)} y2={y(s.toRow)} />
            )}
            {s.kind === 'lost' && (
              <path
                d={`M${String(x(s.from))} ${String(y(s.fromRow) - 8)}v16M${String(x(s.to))} ${String(y(s.fromRow) - 8)}v16`}
              />
            )}
          </g>
        ))}
        {graph.marks.map((mark, index) => (
          <Symbol key={index} mark={mark} x={x(mark.at)} y={y(mark.row)} bottom={bottom} />
        ))}
        {running && last && (
          <circle cx={x(last.to)} cy={y(last.toRow)} r="5" className="now-marker" />
        )}
      </svg>
    </div>
  )
}

function Symbol({ mark, x, y, bottom }: { mark: Mark; x: number; y: number; bottom: number }) {
  return (
    <g className={`mark ${mark.kind}`}>
      <title>{mark.label}</title>
      {(mark.kind === 'failed_call' || mark.kind === 'end_failed') && (
        <path
          d="M-5 -5L5 5M5 -5L-5 5"
          transform={`translate(${String(x)} ${String(y)}) scale(${mark.kind === 'end_failed' ? '1.5' : '1'})`}
        />
      )}
      {mark.kind === 'webhook' && (
        <path d="M0 -7L6 4H-6Z" transform={`translate(${String(x)} ${String(bottom + 15)})`} />
      )}
      {mark.kind === 'end_done' && <circle cx={x} cy={y} r="6" />}
      {mark.kind === 'recovered' && <circle cx={x} cy={y} r="4" />}
    </g>
  )
}

export function GraphKey() {
  return (
    <ul className="key" aria-label="How to read the graph">
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="segment move">
            <line x1="2" y1="3" x2="26" y2="11" />
          </g>
        </svg>
        Moving
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="segment retry">
            <rect x="1" y="2" width="26" height="10" />
            <line x1="1" y1="7" x2="27" y2="7" />
          </g>
        </svg>
        Waiting to retry
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="segment throttled">
            <line x1="1" y1="7" x2="27" y2="7" />
          </g>
        </svg>
        Waiting for rate limit
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="segment lost">
            <path d="M5 1v12M23 1v12" />
          </g>
        </svg>
        Worker lost
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="mark failed_call">
            <path d="M9 2l10 10M19 2L9 12" />
          </g>
        </svg>
        Failed call
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <g className="mark webhook">
            <path d="M14 2l6 11H8Z" />
          </g>
        </svg>
        Webhook
      </li>
      <li>
        <svg viewBox="0 0 28 14" aria-hidden="true" className="graph">
          <rect width="28" height="14" className="pause-band" />
          <path d="M0 14L14 0M7 14L21 0M14 14L28 0" className="hatch" />
        </svg>
        Queue paused
      </li>
    </ul>
  )
}
