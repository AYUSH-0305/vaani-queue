import { useQueryClient } from '@tanstack/react-query'
import { type DragEvent, useId, useState } from 'react'
import { Link } from 'react-router'

import { api } from '../api'
import { LANGUAGES } from '../words'

interface Result {
  key: string
  name: string
  status: 'sending' | 'added' | 'existing' | 'failed'
  jobId?: string
  problem?: string
}

export function Upload() {
  const client = useQueryClient()
  const inputId = useId()
  const languageId = useId()
  const [language, setLanguage] = useState('unknown')
  const [results, setResults] = useState<Result[]>([])
  const [over, setOver] = useState(false)

  const update = (key: string, change: Partial<Result>) => {
    setResults((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)))
  }

  const send = async (files: File[]) => {
    const batch = files.map((file) => ({ file, key: crypto.randomUUID() }))
    setResults(batch.map(({ file, key }) => ({ key, name: file.name, status: 'sending' })))
    // One at a time: the service hashes and measures each file as it arrives.
    for (const { file, key } of batch) {
      try {
        const job = await api.upload(file, language)
        update(key, { status: job.deduplicated ? 'existing' : 'added', jobId: job.id })
      } catch (error) {
        update(key, { status: 'failed', problem: (error as Error).message })
      }
      await client.invalidateQueries({ queryKey: ['jobs'] })
    }
  }

  const drop = (event: DragEvent) => {
    event.preventDefault()
    setOver(false)
    void send([...event.dataTransfer.files])
  }

  return (
    <section
      className={over ? 'upload over' : 'upload'}
      aria-label="Add audio"
      onDragOver={(event) => {
        event.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => {
        setOver(false)
      }}
      onDrop={drop}
    >
      <div className="field">
        <label htmlFor={languageId}>Spoken language</label>
        <select
          id={languageId}
          value={language}
          onChange={(event) => {
            setLanguage(event.target.value)
          }}
        >
          {Object.entries(LANGUAGES).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </div>
      <div className="picker">
        <input
          id={inputId}
          type="file"
          multiple
          accept="audio/*,video/webm,video/mp4,.amr,.wma"
          onChange={(event) => {
            void send([...(event.target.files ?? [])])
            event.target.value = ''
          }}
        />
        <label htmlFor={inputId} className="button">
          Choose audio files
        </label>
        <span className="soft">or drop them here. Up to 2 hours each.</span>
      </div>
      {results.length > 0 && (
        <ul className="results" aria-live="polite">
          {results.map((r) => (
            <li key={r.key}>
              <span className="clip">{r.name}</span>{' '}
              {r.status === 'sending' && <span className="soft">Uploading</span>}
              {r.jobId && (
                <Link to={`/jobs/${r.jobId}`}>
                  {r.status === 'existing' ? 'Already added, open it' : 'Added, open it'}
                </Link>
              )}
              {r.status === 'failed' && <span className="bad">{r.problem}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
