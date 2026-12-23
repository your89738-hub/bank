/**
 * Browser-level fake of the OpenFlow API for UI E2E.
 *
 * Every response mirrors the shapes in `src/types.ts`, so the React app is exercised
 * unmodified: the real fetch wrapper, token handling, error paths and page state all run.
 * The fake keeps just enough state (forms, extractions, customers) for a full journey.
 */

import { Buffer } from 'node:buffer'

import type { Page, Route } from '@playwright/test'

import type {
  Customer,
  DashboardSummary,
  ExtractedFieldValues,
  Extraction,
  FormRow,
  Page as PageResult,
  ReportKind,
  ReportResult,
  User,
  VerificationFields,
} from '../src/types'

export const TOKEN = 'e2e-session-token'
export const PASSWORD = 'openflow-2026-secret'
export const FORM_ID = 'FRM-2026-ABC123'
export const CUSTOMER_ID = 'CUS-000001'

const CREATED_AT = '2026-12-17T06:30:00Z'
const BRANCHES = ['Meiktila', 'Mandalay', 'Yangon', 'Naypyidaw'] as const

/** A real 1x1 PNG, so the preview `<img>` actually decodes. */
export const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII=',
  'base64',
)

export const ADMIN: User = {
  id: '507f1f77bcf86cd799439012',
  email: 'admin@example.com',
  full_name: 'U Admin',
  role: 'admin',
  branch: null,
  is_active: true,
  created_at: '2026-01-05T02:00:00Z',
}

export const CLERK: User = {
  id: '507f1f77bcf86cd799439011',
  email: 'clerk@example.com',
  full_name: 'Daw Hla',
  role: 'user',
  branch: 'Meiktila',
  is_active: true,
  created_at: '2026-01-06T02:00:00Z',
}

const REPORT_TITLES: Record<ReportKind, string> = {
  daily_processing: 'Daily Processing Report',
  monthly_processing: 'Monthly Processing Report',
  user_activity: 'User Activity Report',
  extraction_accuracy: 'Extraction Accuracy Report',
  rpa_success: 'RPA Success & Failure Report',
}

const EXTRACTION_FIELDS: ExtractedFieldValues = {
  full_name: 'Aung Aung',
  nrc_number: '12/ABC(N)123456',
  date_of_birth: '1990-05-04',
  phone_number: '09771234567',
  address: 'No. 12, Meiktila',
  branch: 'Meiktila',
  account_type: 'Savings',
  initial_deposit: 50_000,
  form_date: '2026-12-17',
  currency: 'MMK',
  product_name: 'Savings Plus',
  account_type_2: null,
  account_type_3: null,
  father_name: 'U Ba',
  gender: 'Male',
  marital_status: 'Single',
  nationality: 'Myanmar',
  email: 'aung@example.com',
  passport_number: null,
  passport_expiry_place: null,
  visa_expiry_date: null,
  education: 'Graduate',
  permanent_address: null,
  occupation: 'Employed',
  sector: null,
  company_name: 'Example Co',
  designation: 'Clerk',
  source_of_income: 'Salary',
  estimated_annual_income: '1-5 Mil',
  minor_name: null,
  minor_nrc: null,
  minor_date_of_birth: null,
  minor_relationship: null,
  nominee_name: 'Daw Mya',
  nominee_account_number: '123456789',
  nominee_nrc: '12/XYZ(N)654321',
  nominee_mobile: '09123456789',
  nominee_address: null,
  nominee_relationship: 'Spouse',
  introducer_name: null,
  introducer_nrc: null,
  introducer_account_number: null,
  introducer_2_name: null,
  introducer_2_nrc: null,
  introducer_2_account_number: null,
}

const EXTRACTION_CONFIDENCE: Extraction['confidence'] = {
  full_name: null,
  nrc_number: null,
  date_of_birth: 0.95,
  phone_number: null,
  address: null,
  branch: null,
  account_type: 0.96,
  initial_deposit: null,
  form_date: 0.94,
  currency: 0.93,
  product_name: null,
  account_type_2: 0.91,
  account_type_3: 0.9,
  father_name: null,
  gender: 0.95,
  marital_status: 0.94,
  nationality: 0.97,
  email: null,
  passport_number: null,
  passport_expiry_place: null,
  visa_expiry_date: null,
  education: 0.92,
  permanent_address: null,
  occupation: 0.9,
  sector: null,
  company_name: null,
  designation: null,
  source_of_income: 0.89,
  estimated_annual_income: 0.88,
  minor_name: null,
  minor_nrc: null,
  minor_date_of_birth: 0.9,
  minor_relationship: null,
  nominee_name: null,
  nominee_account_number: null,
  nominee_nrc: null,
  nominee_mobile: null,
  nominee_address: null,
  nominee_relationship: null,
  introducer_name: null,
  introducer_nrc: null,
  introducer_account_number: null,
  introducer_2_name: null,
  introducer_2_nrc: null,
  introducer_2_account_number: null,
}

type VerificationBody = {
  decision: 'approve' | 'reject'
  fields?: VerificationFields
  note?: string
}

export type MockState = {
  user: User
  forms: FormRow[]
  pageRequests: string[]
  customers: Customer[]
  extractions: Map<string, Extraction>
  loginAttempts: number
  verificationBodies: VerificationBody[]
  reportQueries: Array<{ kind: string; params: Record<string, string> }>
  exports: string[]
  extractionOverrides?: MockExtractionOverrides
}

export type MockExtractionOverrides = {
  fields?: Partial<Extraction['fields']>
  confidence?: Partial<Extraction['confidence']>
  nrc_digits?: Partial<Extraction['nrc_digits']>
  warnings?: string[]
  validation?: Extraction['validation']
}

export type MockOptions = {
  user?: User
  forms?: FormRow[]
  customers?: Customer[]
  /** Overrides merged into every extraction the fake engine creates. */
  extraction?: MockExtractionOverrides
}

function makeFormRow(
  status: FormRow['status'] = 'draft',
  filename = 'account-opening.png',
  trainingConsent = false,
): FormRow {
  return {
    id: '507f1f77bcf86cd799439021',
    form_id: FORM_ID,
    branch: 'Meiktila',
    original_filename: filename,
    content_type: 'image/png',
    size_bytes: PNG.length,
    status,
    owner_id: CLERK.id,
    owner_name: CLERK.full_name,
    created_at: CREATED_AT,
    duplicate: false,
    training_consent: trainingConsent,
    pages: [
      {
        index: 0,
        original_filename: filename,
        content_type: 'image/png',
        size_bytes: PNG.length,
        created_at: CREATED_AT,
      },
    ],
    page_count: 1,
  }
}

function makeExtraction(
  formId: string,
  attempt = 1,
  overrides: MockExtractionOverrides = {},
): Extraction {
  return {
    id: '507f1f77bcf86cd799439031',
    form_id: formId,
    fields: { ...EXTRACTION_FIELDS, ...(overrides.fields ?? {}) },
    confidence: {
      ...EXTRACTION_CONFIDENCE,
      ...(overrides.confidence ?? {}),
    },
    nrc_digits: { township: null, serial: null, ...(overrides.nrc_digits ?? {}) },
    warnings: [...(overrides.warnings ?? [])],
    validation: overrides.validation ?? { passed: true, issues: [], missing_fields: [] },
    template_version: 'v2-mcb-2026',
    engine_version: 'openflow-ai-0.7.0',
    attempt,
    image: {},
    field_boxes: {},
    timings_ms: { preprocess: 12.5, extract: 20, total: 32.5 },
    created_at: CREATED_AT,
  }
}

function makeCustomer(fields: VerificationFields, createdBy: string): Customer {
  return {
    id: '507f1f77bcf86cd799439041',
    customer_id: CUSTOMER_ID,
    form_id: FORM_ID,
    ...fields,
    status: 'approved',
    created_by: createdBy,
    created_at: CREATED_AT,
    masked: false,
  }
}

function json(route: Route, body: unknown, status = 200): Promise<void> {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })
}

function readBody<T>(route: Route): T {
  const raw = route.request().postData()
  return raw ? (JSON.parse(raw) as T) : ({} as T)
}

function authorized(route: Route): boolean {
  return route.request().headers()['authorization'] === `Bearer ${TOKEN}`
}

function pageOf<T>(items: T[], page: number, limit: number): PageResult<T> {
  const pages = items.length === 0 ? 0 : Math.ceil(items.length / limit)
  return {
    items: items.slice((page - 1) * limit, page * limit),
    total: items.length,
    page,
    limit,
    pages,
  }
}

function summaryFor(state: MockState): DashboardSummary {
  const approved = state.customers.filter((row) => row.status === 'approved').length
  const rejected = state.customers.filter((row) => row.status === 'rejected').length
  const pending = state.customers.filter((row) => row.status === 'draft').length
  return {
    scope: state.user.role,
    total_customers: state.customers.length,
    customers_today: state.customers.length,
    pending_customers: pending,
    approved_customers: approved,
    rejected_customers: rejected,
    branches: BRANCHES.map((branch) => ({
      branch,
      count: state.customers.filter((row) => row.branch === branch).length,
    })),
    users:
      state.user.role === 'admin'
        ? { total: 4, active: 4, admins: 1, general_users: 3 }
        : null,
  }
}

function reportFor(kind: ReportKind, params: URLSearchParams): ReportResult {
  const day = params.get('date')
  const month = params.get('month')
  const start = params.get('start_date')
  const end = params.get('end_date')
  const startDate = day ?? start ?? (month ? `${month}-01` : '2026-12-01')
  const endDate = day ?? end ?? (month ? `${month}-28` : '2026-12-17')
  const period =
    day ??
    month ??
    (start && end ? `${start} to ${end}` : 'Selected period')

  return {
    kind,
    title: REPORT_TITLES[kind],
    period_label: period,
    start_date: startDate,
    end_date: endDate,
    generated_at: CREATED_AT,
    summary: [
      { label: 'Forms uploaded', value: 1, hint: 'one branch' },
      { label: 'Extractions', value: 1, hint: null },
      { label: 'Approved customers', value: 1, hint: null },
    ],
    sections: [
      {
        key: 'by_branch',
        title: 'Branch activity',
        columns: [
          { key: 'branch', label: 'Branch', align: 'left' },
          { key: 'uploads', label: 'Uploads', align: 'right' },
          { key: 'approved', label: 'Approved', align: 'right' },
        ],
        rows: [{ branch: 'Meiktila', uploads: 1, approved: 1 }],
        totals: { branch: 'Total', uploads: 1, approved: 1 },
      },
    ],
    notes: ['Synthetic data from the mocked UI E2E backend.'],
  }
}

async function handle(route: Route, state: MockState): Promise<void> {
  const request = route.request()
  const method = request.method()
  const url = new URL(request.url())
  const path = url.pathname

  if (path === '/api/auth/login' && method === 'POST') {
    state.loginAttempts += 1
    const body = readBody<{ email?: string; password?: string }>(route)
    if (
      body.email?.trim().toLowerCase() === state.user.email &&
      body.password === PASSWORD
    ) {
      await json(route, {
        access_token: TOKEN,
        token_type: 'bearer',
        expires_in: 900,
        user: state.user,
      })
    } else {
      await json(route, { detail: 'Invalid email or password' }, 401)
    }
    return
  }

  if (!authorized(route)) {
    await json(route, { detail: 'Not authenticated' }, 401)
    return
  }

  if (path === '/api/auth/me' && method === 'GET') {
    await json(route, state.user)
    return
  }

  if (path === '/api/auth/logout' && method === 'POST') {
    await route.fulfill({ status: 204, body: '' })
    return
  }

  if (path === '/api/dashboard/summary' && method === 'GET') {
    await json(route, summaryFor(state))
    return
  }

  if (path === '/api/customers' && method === 'GET') {
    const page = Number(url.searchParams.get('page') ?? 1)
    const limit = Number(url.searchParams.get('limit') ?? 20)
    await json(route, pageOf(state.customers, page, limit))
    return
  }

  const customerMatch = path.match(/^\/api\/customers\/([^/]+)$/)
  if (customerMatch && method === 'GET') {
    const customer = state.customers.find(
      (row) => row.id === decodeURIComponent(customerMatch[1] ?? ''),
    )
    await json(route, customer ?? { detail: 'Customer record not found' }, customer ? 200 : 404)
    return
  }

  if (path === '/api/forms' && method === 'GET') {
    const page = Number(url.searchParams.get('page') ?? 1)
    const limit = Number(url.searchParams.get('limit') ?? 20)
    const status = url.searchParams.get('status')
    const branch = url.searchParams.get('branch')
    const search = (url.searchParams.get('search') ?? '').trim().toLowerCase()
    const rows = state.forms.filter((row) => {
      if (status && row.status !== status) return false
      if (branch && row.branch !== branch) return false
      if (
        search &&
        !row.form_id.toLowerCase().includes(search) &&
        !row.original_filename.toLowerCase().includes(search)
      ) {
        return false
      }
      return true
    })
    await json(route, pageOf(rows, page, limit))
    return
  }

  if (path === '/api/forms' && method === 'POST') {
    const filename = url.searchParams.get('filename') ?? 'scan.png'
    const trainingConsent = url.searchParams.get('training_consent') === 'true'
    const row = makeFormRow('draft', filename, trainingConsent)
    state.forms.unshift(row)
    await json(route, row, 201)
    return
  }

  const appendMatch = path.match(/^\/api\/forms\/([^/]+)\/pages$/)
  if (appendMatch && method === 'POST') {
    const formId = decodeURIComponent(appendMatch[1] ?? '')
    const row = state.forms.find((item) => item.form_id === formId)
    if (!row) {
      await json(route, { detail: 'Form not found' }, 404)
      return
    }
    if (row.status !== 'draft') {
      await json(route, { detail: 'Form has already been verified' }, 409)
      return
    }
    if (row.page_count >= 4) {
      await json(route, { detail: 'A form can have at most 4 pages' }, 409)
      return
    }
    const filename = url.searchParams.get('filename') ?? 'page.png'
    const index = row.page_count
    row.pages.push({
      index,
      original_filename: filename,
      content_type: 'image/png',
      size_bytes: PNG.length,
      created_at: CREATED_AT,
    })
    row.page_count = row.pages.length
    await json(route, row, 201)
    return
  }

  const pageMatch = path.match(/^\/api\/forms\/([^/]+)\/pages\/(\d+)\/file$/)
  if (pageMatch && method === 'GET') {
    const formId = decodeURIComponent(pageMatch[1] ?? '')
    const index = Number(pageMatch[2])
    const row = state.forms.find((item) => item.form_id === formId)
    if (!row || !row.pages.some((page) => page.index === index)) {
      await json(route, { detail: 'Form page not found' }, 404)
      return
    }
    state.pageRequests.push(path)
    await route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
    return
  }

  const formMatch = path.match(/^\/api\/forms\/([^/]+)\/(file|extract|extraction|verification)$/)
  if (formMatch) {
    const formId = decodeURIComponent(formMatch[1] ?? '')
    const action = formMatch[2]
    const row = state.forms.find((item) => item.form_id === formId)
    if (!row) {
      await json(route, { detail: 'Form not found' }, 404)
      return
    }

    if (action === 'file' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
      return
    }

    if (action === 'extraction' && method === 'GET') {
      const extraction = state.extractions.get(formId)
      await json(
        route,
        extraction ?? { detail: 'No extraction yet for this form' },
        extraction ? 200 : 404,
      )
      return
    }

    if (action === 'extract' && method === 'POST') {
      const previous = state.extractions.get(formId)
      const extraction = makeExtraction(
        formId,
        (previous?.attempt ?? 0) + 1,
        state.extractionOverrides,
      )
      state.extractions.set(formId, extraction)
      await json(route, extraction, 201)
      return
    }

    if (action === 'verification' && method === 'POST') {
      const body = readBody<VerificationBody>(route)
      state.verificationBodies.push(body)
      if (body.decision === 'approve') {
        if (!body.fields) {
          await json(route, { detail: 'Required customer fields are missing' }, 422)
          return
        }
        const customer = makeCustomer(body.fields, state.user.id)
        state.customers.unshift(customer)
        row.status = 'approved'
        await json(route, {
          decision: 'approve',
          form: row,
          customer,
          verification: {
            id: '507f1f77bcf86cd799439051',
            form_id: formId,
            customer_id: customer.customer_id,
            actor_id: state.user.id,
            action: 'approve',
            changes: [],
            note: body.note ?? null,
            created_at: CREATED_AT,
          },
          attempt: state.extractions.get(formId)?.attempt ?? null,
        })
      } else {
        row.status = 'rejected'
        await json(route, {
          decision: 'reject',
          form: row,
          customer: null,
          verification: {
            id: '507f1f77bcf86cd799439052',
            form_id: formId,
            customer_id: null,
            actor_id: state.user.id,
            action: 'reject',
            changes: [],
            note: body.note ?? null,
            created_at: CREATED_AT,
          },
          attempt: state.extractions.get(formId)?.attempt ?? null,
        })
      }
      return
    }
  }

  if (path === '/api/audit' && method === 'GET') {
    await json(route, {
      items: [
        {
          id: '507f1f77bcf86cd799439061',
          actor_id: state.user.id,
          actor_role: state.user.role,
          action: 'login',
          entity: 'users',
          entity_id: state.user.id,
          detail: { result: 'success' },
          ip_address: '127.0.0.1',
          user_agent: 'Playwright',
          created_at: CREATED_AT,
        },
      ],
      total: 1,
      page: 1,
      limit: 20,
      pages: 1,
    })
    return
  }

  const exportMatch = path.match(/^\/api\/reports\/([^/]+)\/export$/)
  if (exportMatch && method === 'GET') {
    const kind = exportMatch[1] ?? ''
    const format = url.searchParams.get('format') === 'pdf' ? 'pdf' : 'xlsx'
    state.exports.push(`${kind}:${format}`)
    await route.fulfill({
      status: 200,
      contentType:
        format === 'xlsx'
          ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
          : 'application/pdf',
      body:
        format === 'xlsx'
          ? Buffer.from('PK\x03\x04openflow-e2e')
          : Buffer.from('%PDF-1.4\nopenflow-e2e'),
    })
    return
  }

  const reportMatch = path.match(/^\/api\/reports\/([^/]+)$/)
  if (reportMatch && method === 'GET') {
    const kind = reportMatch[1] as ReportKind
    state.reportQueries.push({
      kind,
      params: Object.fromEntries(url.searchParams.entries()),
    })
    await json(route, reportFor(kind, url.searchParams))
    return
  }

  await json(route, { detail: `No mock for ${method} ${path}` }, 404)
}

/** Install the stateful `/api/**` fake and return its mutable state for assertions. */
export async function installMockApi(
  page: Page,
  options: MockOptions = {},
): Promise<MockState> {
  const state: MockState = {
    user: options.user ?? CLERK,
    forms: [...(options.forms ?? [])],
    pageRequests: [],
    customers: [...(options.customers ?? [])],
    extractions: new Map(),
    loginAttempts: 0,
    verificationBodies: [],
    reportQueries: [],
    exports: [],
    extractionOverrides: options.extraction,
  }

  await page.route('**/api/**', async (route) => {
    try {
      await handle(route, state)
    } catch (error) {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ detail: `Mock API failure: ${String(error)}` }),
      })
    }
  })

  return state
}

/** Start the app already signed in, without repeating the login screen in every test. */
export async function seedSession(page: Page): Promise<void> {
  await page.addInitScript((token) => {
    try {
      window.sessionStorage.setItem('openflow.token', token)
    } catch {
      // about:blank and other opaque origins have no storage; the app origin does.
    }
  }, TOKEN)
}


/** Fake camera stream (a canvas) so camera capture can run in headless Chromium. */
export async function installCameraMock(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 480
    const context = canvas.getContext('2d')
    if (context) {
      context.fillStyle = '#ffffff'
      context.fillRect(0, 0, canvas.width, canvas.height)
      context.fillStyle = '#111111'
      context.font = '48px sans-serif'
      context.fillText('SCAN', 40, 240)
    }
    const stream = canvas.captureStream(15)
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: async () => stream },
    })
  })
}
