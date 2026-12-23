import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, apiUrl, getToken, onUnauthorized, setToken } from './api'

function memoryStorage(): Storage {
  const values = new Map<string, string>()
  return {
    get length() {
      return values.size
    },
    clear() {
      values.clear()
    },
    getItem(key) {
      return values.get(key) ?? null
    },
    key(index) {
      return [...values.keys()][index] ?? null
    },
    removeItem(key) {
      values.delete(key)
    },
    setItem(key, value) {
      values.set(key, String(value))
    },
  }
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('api client', () => {
  let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>
  const cleanups: Array<() => void> = []

  beforeEach(() => {
    fetchMock = vi.fn<typeof fetch>()
    vi.stubGlobal('sessionStorage', memoryStorage())
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    for (const cleanup of cleanups.splice(0)) {
      cleanup()
    }
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
  })

  it('stores and clears the bearer token in sessionStorage', () => {
    expect(getToken()).toBeNull()
    setToken('token-1')
    expect(getToken()).toBe('token-1')
    setToken(null)
    expect(getToken()).toBeNull()
  })

  it('sends JSON login credentials and parses the response', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ access_token: 'token-1', token_type: 'bearer', user: { id: 'u1' } }),
    )

    const result = await api.login('clerk@example.com', 'openflow-2026-secret')

    expect(result.access_token).toBe('token-1')
    const [path, init] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/auth/login')
    expect(init?.method).toBe('POST')
    expect(new Headers(init?.headers).get('Content-Type')).toBe('application/json')
    expect(init?.body).toBe(
      JSON.stringify({ email: 'clerk@example.com', password: 'openflow-2026-secret' }),
    )
  })

  it('adds the Authorization header to authenticated requests', async () => {
    setToken('token-1')
    fetchMock.mockResolvedValueOnce(jsonResponse({ id: 'u1' }))

    await api.me()

    const [path, init] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/auth/me')
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-1')
  })

  it('filters empty query values and encodes search terms', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total: 0, page: 1, limit: 20 }))

    await api.customers({ search: 'a b', branch: 'Yangon', status: '', page: 1, limit: 20 })

    const [path] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/customers?search=a+b&branch=Yangon&page=1&limit=20')
  })

  it('uploads a file without forcing a JSON content type', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ form_id: 'FRM-1' }))
    const file = new File(['image-bytes'], 'scan 1.png', { type: 'image/png' })

    await api.uploadForm(file)

    const [path, init] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/forms?filename=scan+1.png')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBe(file)
    expect(new Headers(init?.headers).get('Content-Type')).toBeNull()
  })

  it('prefixes API paths with VITE_API_BASE_URL for a separate backend host', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://openflow-api.onrender.com/')
    setToken('token-1')
    fetchMock.mockResolvedValueOnce(jsonResponse({ id: 'u1' }))

    await api.me()

    expect(apiUrl('/api/auth/me')).toBe('https://openflow-api.onrender.com/api/auth/me')
    const [path, init] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('https://openflow-api.onrender.com/api/auth/me')
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-1')

    fetchMock.mockResolvedValueOnce(jsonResponse({ form_id: 'FRM-1' }))
    const file = new File(['image-bytes'], 'scan 1.png', { type: 'image/png' })
    await api.uploadForm(file, true)
    const [uploadPath] = fetchMock.mock.calls[1] ?? []
    expect(uploadPath).toBe(
      'https://openflow-api.onrender.com/api/forms?filename=scan+1.png&training_consent=true',
    )

    fetchMock.mockResolvedValueOnce(new Response(new Blob(['png']), { status: 200 }))
    await api.formBlob('FRM-1')
    const [blobPath] = fetchMock.mock.calls[2] ?? []
    expect(blobPath).toBe('https://openflow-api.onrender.com/api/forms/FRM-1/file')
  })

  it('adds training_consent only when the uploader opts in', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ form_id: 'FRM-1' }))
    const file = new File(['image-bytes'], 'scan 1.png', { type: 'image/png' })

    await api.uploadForm(file, true)

    const [path] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/forms?filename=scan+1.png&training_consent=true')
  })

  it('appends form pages and downloads a page by index', async () => {
    setToken('token-1')
    fetchMock.mockResolvedValueOnce(jsonResponse({ form_id: 'FRM-1', page_count: 2 }))
    const file = new File(['page-2'], 'page 04.png', { type: 'image/png' })

    await api.appendFormPage('FRM-1', file)

    const [path, init] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe('/api/forms/FRM-1/pages?filename=page+04.png')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBe(file)
    expect(new Headers(init?.headers).get('Content-Type')).toBeNull()

    fetchMock.mockResolvedValueOnce(new Response(new Blob(['page-2']), { status: 200 }))
    const blob = await api.formPageBlob('FRM-1', 1)
    expect(blob).toBeInstanceOf(Blob)
    const [pagePath, pageInit] = fetchMock.mock.calls[1] ?? []
    expect(pagePath).toBe('/api/forms/FRM-1/pages/1/file')
    expect(new Headers(pageInit?.headers).get('Authorization')).toBe('Bearer token-1')
  })

  it('clears the token and calls the unauthorized handler on 401', async () => {
    setToken('expired-token')
    const handler = vi.fn()
    cleanups.push(onUnauthorized(handler))
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'Session expired' }, 401))

    await expect(api.me()).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      message: 'Session expired',
    })

    expect(getToken()).toBeNull()
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('stops calling the unauthorized handler after unsubscribe', async () => {
    const first = vi.fn()
    const second = vi.fn()
    const unsubscribe = onUnauthorized(first)
    cleanups.push(onUnauthorized(second))
    unsubscribe()
    setToken('expired-token')
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'Session expired' }, 401))

    await expect(api.me()).rejects.toBeInstanceOf(ApiError)

    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledTimes(1)
  })

  it('joins validation detail messages and falls back for non-JSON errors', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ detail: [{ msg: 'field required' }, { msg: 'invalid date' }] }, 422),
    )

    await expect(api.login('clerk@example.com', 'password')).rejects.toMatchObject({
      status: 422,
      message: 'field required, invalid date',
    })

    fetchMock.mockResolvedValueOnce(new Response('upstream error', { status: 503 }))

    await expect(api.me()).rejects.toMatchObject({
      status: 503,
      message: 'Request failed (503)',
    })
  })

  it('maps network failures to a reachable-server message', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('network down'))

    await expect(api.me()).rejects.toMatchObject({
      status: 0,
      message: 'Cannot reach the server. Is the backend running?',
    })
  })

  it('returns undefined for 204 responses and streams binary blobs', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))

    await expect(api.logout()).resolves.toBeUndefined()

    setToken('token-1')
    fetchMock.mockResolvedValueOnce(new Response(new Blob(['image-bytes']), { status: 200 }))
    const blob = await api.formBlob('FRM-1')
    expect(blob).toBeInstanceOf(Blob)
    const [path, init] = fetchMock.mock.calls[1] ?? []
    expect(path).toBe('/api/forms/FRM-1/file')
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-1')
  })

  it('builds report export URLs with format and filters empty params', async () => {
    fetchMock.mockResolvedValueOnce(new Response(new Blob(['xlsx']), { status: 200 }))

    await api.reportExport('daily_processing', 'xlsx', { date: '2026-12-17', month: '' })

    const [path] = fetchMock.mock.calls[0] ?? []
    expect(path).toBe(
      '/api/reports/daily_processing/export?date=2026-12-17&format=xlsx',
    )
  })
})
