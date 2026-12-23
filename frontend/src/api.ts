/** Thin fetch wrapper. One place handles the token, errors and 401s. */

import type {
  AuditAction,
  AuditEvent,
  Branch,
  Customer,
  DashboardSummary,
  Extraction,
  FormRow,
  LoginResult,
  Page,
  RecordStatus,
  ReportKind,
  ReportResult,
  Role,
  RpaLog,
  RpaStatus,
  RpaSummary,
  RpaSyncResult,
  TokenResult,
  User,
  VerificationFields,
  VerificationResult,
} from './types'

const TOKEN_KEY = 'openflow.token'

let unauthorizedHandler: (() => void) | null = null

/**
 * Optional absolute backend origin (for example the Render URL) when the frontend is
 * hosted separately from the API. Empty keeps relative same-origin `/api` requests for
 * the local Vite proxy and the production Nginx gateway.
 */
export function apiUrl(path: string): string {
  const configured = import.meta.env.VITE_API_BASE_URL
  const base = typeof configured === 'string' ? configured.trim().replace(/\/+$/, '') : ''
  if (!base) {
    return path
  }
  return `${base}${path.startsWith('/') ? path : `/${path}`}`
}

/** Called when the backend rejects the stored token, so the app can return to sign in. */
export function onUnauthorized(handler: () => void): () => void {
  unauthorizedHandler = handler
  return () => {
    if (unauthorizedHandler === handler) {
      unauthorizedHandler = null
    }
  }
}

// sessionStorage keeps the bearer token out of long-lived browser storage: closing the
// tab clears it, and another tab does not inherit the session.
export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null): void {
  if (token === null) {
    sessionStorage.removeItem(TOKEN_KEY)
  } else {
    sessionStorage.setItem(TOKEN_KEY, token)
  }
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type DetailItem = { msg?: string }

function readMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') {
      return detail
    }
    if (Array.isArray(detail)) {
      const messages = (detail as DetailItem[])
        .map((item) => item.msg)
        .filter((item): item is string => typeof item === 'string')
      if (messages.length > 0) {
        return messages.join(', ')
      }
    }
  }
  return `Request failed (${status})`
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers = new Headers(init.headers)
  // A string body is JSON; a File/Blob body keeps the browser's own content type.
  if (typeof init.body === 'string') {
    headers.set('Content-Type', 'application/json')
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  let response: Response
  try {
    response = await fetch(apiUrl(path), { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Is the backend running?')
  }

  if (response.status === 401 && token) {
    setToken(null)
    unauthorizedHandler?.()
  }

  if (!response.ok) {
    let body: unknown = null
    try {
      body = await response.json()
    } catch {
      body = null
    }
    throw new ApiError(response.status, readMessage(body, response.status))
  }

  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

/** Binary responses (form scans) bypass the JSON reader but share the auth/error rules. */
async function requestBlob(path: string): Promise<Blob> {
  const token = getToken()
  const headers = new Headers()
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  let response: Response
  try {
    response = await fetch(apiUrl(path), { headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Is the backend running?')
  }

  if (response.status === 401 && token) {
    setToken(null)
    unauthorizedHandler?.()
  }

  if (!response.ok) {
    let body: unknown = null
    try {
      body = await response.json()
    } catch {
      body = null
    }
    throw new ApiError(response.status, readMessage(body, response.status))
  }
  return await response.blob()
}

type Query = Record<string, string | number | boolean | null | undefined>

function withQuery(path: string, query: Query = {}): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === '') {
      continue
    }
    params.set(key, String(value))
  }
  const suffix = params.toString()
  return suffix ? `${path}?${suffix}` : path
}

export const api = {
  login(email: string, password: string): Promise<LoginResult> {
    return request('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    })
  },

  logout(): Promise<void> {
    return request('/api/auth/logout', { method: 'POST' })
  },

  me(): Promise<User> {
    return request('/api/auth/me')
  },

  changePassword(currentPassword: string, newPassword: string): Promise<TokenResult> {
    return request('/api/auth/password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    })
  },

  summary(): Promise<DashboardSummary> {
    return request('/api/dashboard/summary')
  },

  customers(query: {
    search?: string
    branch?: Branch | ''
    status?: RecordStatus | ''
    page?: number
    limit?: number
  }): Promise<Page<Customer>> {
    return request(withQuery('/api/customers', { ...query, branch: query.branch || undefined, status: query.status || undefined }))
  },

  customer(id: string): Promise<Customer> {
    return request(`/api/customers/${id}`)
  },

  deleteCustomer(id: string): Promise<void> {
    return request(`/api/customers/${id}`, { method: 'DELETE' })
  },

  forms(query: {
    search?: string
    branch?: Branch | ''
    status?: RecordStatus | ''
    page?: number
    limit?: number
  }): Promise<Page<FormRow>> {
    return request(
      withQuery('/api/forms', {
        ...query,
        branch: query.branch || undefined,
        status: query.status || undefined,
      }),
    )
  },

  uploadForm(file: File, trainingConsent = false): Promise<FormRow> {
    const query: { filename: string; training_consent?: boolean } = {
      filename: file.name,
    }
    if (trainingConsent) {
      query.training_consent = true
    }
    return request(withQuery('/api/forms', query), {
      method: 'POST',
      body: file,
    })
  },

  appendFormPage(formId: string, file: File): Promise<FormRow> {
    return request(withQuery(`/api/forms/${formId}/pages`, { filename: file.name }), {
      method: 'POST',
      body: file,
    })
  },

  formBlob(formId: string): Promise<Blob> {
    return requestBlob(`/api/forms/${formId}/file`)
  },

  formPageBlob(formId: string, pageIndex: number): Promise<Blob> {
    return requestBlob(`/api/forms/${formId}/pages/${pageIndex}/file`)
  },

  extractForm(formId: string): Promise<Extraction> {
    return request(`/api/forms/${formId}/extract`, { method: 'POST' })
  },

  formExtraction(formId: string): Promise<Extraction> {
    return request(`/api/forms/${formId}/extraction`)
  },

  deleteForm(formId: string): Promise<void> {
    return request(`/api/forms/${formId}`, { method: 'DELETE' })
  },

  verifyForm(
    formId: string,
    input: {
      decision: 'approve' | 'reject'
      fields?: VerificationFields
      note?: string
    },
  ): Promise<VerificationResult> {
    return request(`/api/forms/${formId}/verification`, {
      method: 'POST',
      body: JSON.stringify(input),
    })
  },

  users(query: {
    search?: string
    role?: Role | ''
    branch?: Branch | ''
    is_active?: boolean | ''
    page?: number
    limit?: number
  }): Promise<Page<User>> {
    return request(
      withQuery('/api/users', {
        ...query,
        role: query.role || undefined,
        branch: query.branch || undefined,
        is_active: query.is_active === '' ? undefined : query.is_active,
      }),
    )
  },

  createUser(input: {
    email: string
    full_name: string
    role: Role
    branch: Branch | null
    password: string
  }): Promise<User> {
    return request('/api/users', { method: 'POST', body: JSON.stringify(input) })
  },

  updateUser(
    id: string,
    changes: {
      full_name?: string
      role?: Role
      branch?: Branch | null
      is_active?: boolean
    },
  ): Promise<User> {
    return request(`/api/users/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(changes),
    })
  },

  resetUserPassword(id: string, password: string): Promise<void> {
    return request(`/api/users/${id}/password`, {
      method: 'POST',
      body: JSON.stringify({ password }),
    })
  },

  deleteUser(id: string): Promise<void> {
    return request(`/api/users/${id}`, { method: 'DELETE' })
  },

  audit(query: {
    action?: AuditAction | ''
    entity?: string
    page?: number
    limit?: number
  }): Promise<Page<AuditEvent>> {
    return request(
      withQuery('/api/audit', {
        ...query,
        action: query.action || undefined,
      }),
    )
  },

  rpaLogs(query: {
    status?: RpaStatus | ''
    customer_id?: string
    page?: number
    limit?: number
  }): Promise<Page<RpaLog>> {
    return request(
      withQuery('/api/rpa/logs', {
        ...query,
        status: query.status || undefined,
      }),
    )
  },

  rpaSummary(): Promise<RpaSummary> {
    return request('/api/rpa/summary')
  },

  syncRpa(): Promise<RpaSyncResult> {
    return request('/api/rpa/sync', { method: 'POST' })
  },

  report(
    kind: ReportKind,
    query: { date?: string; month?: string; start_date?: string; end_date?: string },
  ): Promise<ReportResult> {
    return request(withQuery(`/api/reports/${kind}`, query))
  },

  reportExport(
    kind: ReportKind,
    format: 'xlsx' | 'pdf',
    query: { date?: string; month?: string; start_date?: string; end_date?: string },
  ): Promise<Blob> {
    return requestBlob(withQuery(`/api/reports/${kind}/export`, { ...query, format }))
  },
}
