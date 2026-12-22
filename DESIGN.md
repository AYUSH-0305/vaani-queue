# Console design

## Who uses it
An on-call engineer looking after a transcription queue. They arrive because something is stuck, and
want to know which file, why, and whether it is fixing itself.

## One job per screen
| Screen | Its job |
|---|---|
| Jobs (with upload) | Find the file someone is asking about; add a file |
| Job detail | See how it failed and how it recovered; read and check the transcript |
| System | Decide whether the queue is healthy, and resume it if it is paused |
| Faults (mock mode only) | Break something and watch it recover |

## The distinctive idea: a train graph
Indian Railways section controllers follow trains on a *control chart*: time runs across, stations run
down, and each train is one line. A train on time is a steady diagonal. A held train is a flat line. You
can read a day's trouble from across the room.

A job is the same thing. Time runs across, the states are the stations, and the job is the line:
- **steep** means it is moving; **flat** means it is waiting
- a **hatched flat stretch** is a retry wait, and it visibly grows with each backoff
- a **break in the line** is a worker that died; the line resumes where another worker took over
- a **shaded band** across the chart is a paused queue
- calls that failed are marked with a cross, webhooks with a triangle along the bottom edge

The same events are listed as text under the chart, so nothing depends on seeing it.

Everything else stays plain, so the chart is what people remember.

## Colour
Chart paper and signal lamps. Red, amber and green are used only for state.

| Token | Light | Use |
|---|---|---|
| `paper` | `#F3F6F8` | page |
| `sheet` | `#FFFFFF` | tables, chart |
| `rule` | `#C9D3DB` | chart grid, borders |
| `ink` | `#17242E` | text |
| `ink-soft` | `#50616E` | secondary text |
| `line` | `#1B4F9C` | the job's line, links, primary button |
| `clear` | `#1B6B45` | done |
| `caution` | `#8A5300` | waiting, retrying, paused |
| `danger` | `#B3261E` | failed, dead letter |

State is always given as a word and a lamp shape as well as a colour.

## Type
**Anek** by Ek Type, a Mumbai foundry. One design drawn across Latin, Devanagari, Tamil, Telugu and
Bengali, so a Tamil transcript has the same weight and rhythm as the English around it. It is variable
in width, so table headings and chart labels use the condensed range instead of a second typeface.
Self-hosted through Fontsource. Other scripts fall back to the system's Noto or Nirmala UI.

Scale (rem): 0.8125 notes, 0.9375 body, 1.0625 transcript lead-in, 1.375 page title. Transcripts are
1.25 with line height 1.8, because Indic vowel signs need the room. Numbers use tabular figures.

## Spacing and shape
4 px base: 4, 8, 12, 16, 24, 32, 48. Corners 3 px on controls, square on sheets. No shadows.

## States
- **Loading**: the table keeps its header and says "Loading jobs".
- **Empty**: says what to do next, with the upload control in view.
- **Error**: says what failed and that it is retrying; old data stays on screen, marked as old.
- **Long content**: file names truncate in the middle column with the full name in the title and on the
  detail page; long transcripts scroll with the page; the chart scrolls sideways below 640 px.

## Accessibility
AA contrast for all text and lamps. Everything works from the keyboard, with a 2 px focus ring. The
chart is an image with a text summary. Transcripts carry `lang`. No motion except the now-marker, which
stops under `prefers-reduced-motion`.
