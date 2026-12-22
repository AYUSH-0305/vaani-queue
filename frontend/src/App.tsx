import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, NavLink, Route, Routes } from 'react-router'

import { api, type System } from './api'
import { Problem } from './components/Problem'
import { FaultsPage } from './pages/FaultsPage'
import { JobPage } from './pages/JobPage'
import { JobsPage } from './pages/JobsPage'
import { SystemPage } from './pages/SystemPage'
import { clock, pauseReason } from './words'

export function App() {
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 2000 })
  const mock = system.data?.mode === 'mock'
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top">
        <Link to="/" className="name">
          vaani-queue
        </Link>
        <nav aria-label="Main">
          <NavLink to="/" end>
            Jobs
          </NavLink>
          <NavLink to="/system">System</NavLink>
          {mock && <NavLink to="/faults">Faults</NavLink>}
        </nav>
        {mock && <p className="mode">Mock mode: transcripts are sample text, not recognition</p>}
        {system.data?.mode === 'real' && <p className="mode">Connected to Sarvam</p>}
      </header>
      {system.data?.paused && <PausedBanner system={system.data} />}
      <main id="main">
        <Routes>
          <Route index element={<JobsPage />} />
          <Route path="jobs/:id" element={<JobPage />} />
          <Route path="system" element={<SystemPage query={system} />} />
          <Route path="faults" element={<FaultsPage />} />
          <Route
            path="*"
            element={
              <p>
                There is no page here. <Link to="/">Go to jobs</Link>
              </p>
            }
          />
        </Routes>
      </main>
    </>
  )
}

function PausedBanner({ system }: { system: System }) {
  const client = useQueryClient()
  const resume = useMutation({
    mutationFn: api.resume,
    onSuccess: () => client.invalidateQueries(),
  })
  return (
    <section className="paused" aria-label="Queue paused">
      <div>
        <strong>Queue paused</strong>
        {system.paused_at && ` at ${clock(system.paused_at)}`}. {pauseReason(system.pause_reason)}.
        Files already at Sarvam will still finish. The rest are held safely until you resume.
      </div>
      <button
        type="button"
        onClick={() => {
          resume.mutate()
        }}
        disabled={resume.isPending}
      >
        Resume queue
      </button>
      {resume.error && <Problem error={resume.error} />}
    </section>
  )
}
