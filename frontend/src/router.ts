import { useCallback, useEffect, useState } from 'react'

const DEFAULT_ROUTE = '/dashboard'

function readHash(): string {
  const raw = window.location.hash.replace(/^#/, '')
  if (!raw) {
    return DEFAULT_ROUTE
  }
  const path = raw.startsWith('/') ? raw : `/${raw}`
  return path.split('?')[0] ?? DEFAULT_ROUTE
}

/**
 * A hash router: the dashboard is a handful of screens, so adding a routing library
 * would be more surface than it is worth. `ui-reference` navigates by hash as well.
 */
export function useHashRoute(): {
  route: string
  navigate: (path: string) => void
} {
  const [route, setRoute] = useState(readHash)

  useEffect(() => {
    const onHashChange = () => setRoute(readHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const navigate = useCallback((path: string) => {
    window.location.hash = path
  }, [])

  return { route, navigate }
}
