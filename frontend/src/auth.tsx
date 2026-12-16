import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

import { api, getToken, onUnauthorized, setToken } from './api'
import type { User } from './types'

type AuthValue = {
  user: User | null
  loading: boolean
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  applyToken: (token: string) => void
}

const AuthContext = createContext<AuthValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const token = getToken()
    if (!token) {
      setLoading(false)
      return
    }
    let active = true
    api
      .me()
      .then((profile) => {
        if (active) {
          setUser(profile)
        }
      })
      .catch(() => {
        setToken(null)
      })
      .finally(() => {
        if (active) {
          setLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    return onUnauthorized(() => setUser(null))
  }, [])

  const signIn = useCallback(async (email: string, password: string) => {
    const result = await api.login(email, password)
    setToken(result.access_token)
    setUser(result.user)
  }, [])

  const signOut = useCallback(async () => {
    try {
      await api.logout()
    } catch {
      // A failed logout still clears the local session; the server token expires anyway.
    } finally {
      setToken(null)
      setUser(null)
    }
  }, [])

  const applyToken = useCallback((token: string) => {
    setToken(token)
  }, [])

  const value = useMemo<AuthValue>(
    () => ({ user, loading, signIn, signOut, applyToken }),
    [user, loading, signIn, signOut, applyToken],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthValue {
  const context = useContext(AuthContext)
  if (context === null) {
    throw new Error('useAuth must be used inside AuthProvider')
  }
  return context
}
