import type { JobState } from '../api'
import { STATES } from '../words'

/** Lamp shape differs by tone, so state never depends on colour alone. */
export function StateTag({ state }: { state: JobState }) {
  const { label, tone } = STATES[state]
  return (
    <span className={`state ${tone}`}>
      <svg viewBox="0 0 12 12" aria-hidden="true">
        {tone === 'clear' && <circle cx="6" cy="6" r="5" />}
        {tone === 'moving' && <circle cx="6" cy="6" r="4" className="open" />}
        {tone === 'danger' && <path d="M2 2l8 8M10 2l-8 8" className="cross" />}
      </svg>
      {label}
    </span>
  )
}
