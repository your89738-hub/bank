import { useEffect, useState } from 'react'

type Health = {
  status: string
  service: string
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    fetch('/health', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`)
        }
        return response.json() as Promise<Health>
      })
      .then(setHealth)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') {
          return
        }
        setError(cause instanceof Error ? cause.message : 'Request failed')
      })

    return () => controller.abort()
  }, [])

  const state = health ? 'ok' : error ? 'bad' : 'pending'
  const label = health ? 'API online' : error ? 'API offline' : 'Checking API…'

  return (
    <main className="shell">
      <p className="eyebrow">OpenFlow AI</p>
      <h1>Banking automation console</h1>
      <p className="lede">
        Phase 1 scaffold. The dashboard is built in Phase 4 from the{' '}
        <code>ui-reference/</code> visual sample.
      </p>

      <section className="status" aria-live="polite">
        <span className={`dot ${state}`} aria-hidden="true" />
        <span>{label}</span>
        {health && <code>{health.service}</code>}
        {error && <code>{error}</code>}
      </section>
    </main>
  )
}
