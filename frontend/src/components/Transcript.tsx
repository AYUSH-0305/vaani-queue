import { useMemo, useRef, useState } from 'react'

import type { Word } from '../api'

/** Beyond this, one element per word makes the page slow. The text is shown plain instead. */
const MAX_TIMED_WORDS = 4000

interface Props {
  source: string
  text: string | null
  /** Shown in place of the text while there is none. */
  placeholder: string
  words: Word[] | null
  language: string
}

export function Transcript({ source, text, placeholder, words, language }: Props) {
  const player = useRef<HTMLAudioElement>(null)
  const [time, setTime] = useState(0)
  const timed = useMemo(() => (words && words.length <= MAX_TIMED_WORDS ? words : null), [words])

  const isSpoken = (word: Word) =>
    time > 0 && word.start !== null && word.end !== null && time >= word.start && time < word.end

  return (
    <>
      <audio
        ref={player}
        controls
        preload="metadata"
        src={source}
        onTimeUpdate={(event) => {
          setTime(event.currentTarget.currentTime)
        }}
      />
      {text === null && <p className="soft">{placeholder}</p>}
      {text?.trim() === '' && <p className="soft">Sarvam found no speech in this file.</p>}
      {text && (
        <p className={timed ? 'transcript timed' : 'transcript'} lang={language}>
          {timed
            ? timed.map((word, index) => (
                // A mouse shortcut only. The player does the same job from the keyboard.
                <span
                  key={index}
                  className={isSpoken(word) ? 'spoken' : undefined}
                  onClick={() => {
                    if (player.current && word.start !== null) {
                      player.current.currentTime = word.start
                    }
                  }}
                >
                  {word.text}{' '}
                </span>
              ))
            : text}
        </p>
      )}
    </>
  )
}
