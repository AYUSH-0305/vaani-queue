/** An error in plain words. With `stale`, the page still shows the last good data. */
export function Problem({ error, stale = false }: { error: Error; stale?: boolean }) {
  return (
    <p className="problem" role="alert">
      {error.message}.{stale && ' Showing the last data received. Trying again.'}
    </p>
  )
}
