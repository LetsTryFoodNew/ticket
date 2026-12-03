export default function Spinner({ dark = false, big = false }) {
  const classes = ['spinner']
  if (dark) classes.push('spinner--dark')
  if (big) classes.push('spinner--big')
  return <span className={classes.join(' ')} role="status" aria-label="Loading" />
}

/** Full-width "Loading..." block for a page that is still fetching. */
export function Loading({ text = 'Loading…' }) {
  return (
    <div className="loading-block">
      <Spinner dark /> {text}
    </div>
  )
}
