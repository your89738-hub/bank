/** Shapes returned by the backend. Kept in one place so pages share one definition. */

export type Role = 'admin' | 'user'
export type Branch = 'Meiktila' | 'Mandalay' | 'Yangon' | 'Naypyidaw'
export type AccountType = 'Savings' | 'Current'
export type RecordStatus = 'draft' | 'approved' | 'rejected'
export type AuditAction =
  | 'login'
  | 'logout'
  | 'upload'
  | 'extract'
  | 'verify'
  | 'approve'
  | 'reject'
  | 'delete'
  | 'user_manage'
  | 'export'
  | 'rpa'

export const BRANCHES: Branch[] = ['Meiktila', 'Mandalay', 'Yangon', 'Naypyidaw']

export type User = {
  id: string
  email: string
  full_name: string
  role: Role
  branch: Branch | null
  is_active: boolean
  created_at: string
}

export type Customer = {
  id: string
  customer_id: string
  form_id: string
  full_name: string
  nrc_number: string
  date_of_birth: string
  phone_number: string
  address: string
  branch: Branch
  account_type: AccountType
  initial_deposit: number
  status: RecordStatus
  created_by: string
  created_at: string
  masked: boolean
}

export type FormRow = {
  id: string
  form_id: string
  branch: Branch
  original_filename: string
  content_type: string
  size_bytes: number
  status: RecordStatus
  owner_id: string
  owner_name: string | null
  created_at: string
  duplicate: boolean
}

export type IssueSeverity = 'error' | 'warning'

export type ExtractedFieldValues = {
  full_name: string | null
  nrc_number: string | null
  date_of_birth: string | null
  phone_number: string | null
  address: string | null
  branch: Branch | null
  account_type: AccountType | null
  initial_deposit: number | null
}

export type ExtractionConfidence = Record<keyof ExtractedFieldValues, number | null>

export type NrcDigits = {
  township: string | null
  serial: string | null
}

export type ValidationIssue = {
  field: string | null
  code: string
  message: string
  severity: IssueSeverity
}

export type ValidationReport = {
  passed: boolean
  issues: ValidationIssue[]
  missing_fields: string[]
}

export type Extraction = {
  id: string
  form_id: string
  fields: ExtractedFieldValues
  confidence: ExtractionConfidence
  nrc_digits: NrcDigits
  warnings: string[]
  validation: ValidationReport
  template_version: string
  engine_version: string
  attempt: number
  image: Record<string, unknown>
  field_boxes: Record<string, unknown>
  timings_ms: Record<string, number>
  created_at: string
}

export type VerificationFields = {
  full_name: string
  nrc_number: string
  date_of_birth: string
  phone_number: string
  address: string
  branch: Branch
  account_type: AccountType
  initial_deposit: number
}

export type FieldChange = {
  field: string
  previous: unknown
  corrected: unknown
}

export type Verification = {
  id: string
  form_id: string
  customer_id: string | null
  actor_id: string
  action: 'submit' | 'approve' | 'reject' | 'correct'
  changes: FieldChange[]
  note: string | null
  created_at: string
}

export type VerificationResult = {
  decision: 'approve' | 'reject'
  form: FormRow
  customer: Customer | null
  verification: Verification
  attempt: number | null
}

export type Page<T> = {
  items: T[]
  total: number
  page: number
  limit: number
  pages: number
}

export type BranchTally = { branch: Branch; count: number }

export type UserTally = {
  total: number
  active: number
  admins: number
  general_users: number
}

export type DashboardSummary = {
  scope: Role
  total_customers: number
  customers_today: number
  pending_customers: number
  approved_customers: number
  rejected_customers: number
  branches: BranchTally[]
  users: UserTally | null
}

export type AuditEvent = {
  id: string
  actor_id: string | null
  actor_role: Role | null
  action: AuditAction
  entity: string
  entity_id: string | null
  detail: Record<string, unknown>
  ip_address: string | null
  user_agent: string | null
  created_at: string
}

export type LoginResult = {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  user: User
}

export type TokenResult = {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export const STATUS_LABELS: Record<RecordStatus, string> = {
  draft: 'Pending',
  approved: 'Approved',
  rejected: 'Rejected',
}

export const ACTION_LABELS: Record<AuditAction, string> = {
  login: 'Sign in',
  logout: 'Sign out',
  upload: 'Upload',
  extract: 'Extract',
  verify: 'Verify',
  approve: 'Approve',
  reject: 'Reject',
  delete: 'Delete',
  user_manage: 'Account',
  export: 'Export',
  rpa: 'RPA',
}

export type RpaStatus = 'queued' | 'running' | 'succeeded' | 'failed'

export type RpaLog = {
  id: string
  customer_id: string
  form_id: string
  owner_id: string | null
  status: RpaStatus
  attempt: number
  message: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export type RpaSummary = {
  scope: Role
  total: number
  queued: number
  running: number
  succeeded: number
  failed: number
  success_rate: number | null
}

export type RpaSyncResult = {
  scanned: number
  queued: number
  retries: number
  skipped: number
}

export type ReportKind =
  | 'daily_processing'
  | 'monthly_processing'
  | 'user_activity'
  | 'extraction_accuracy'
  | 'rpa_success'

export type ReportColumn = {
  key: string
  label: string
  align: 'left' | 'right'
}

export type ReportSection = {
  key: string
  title: string
  columns: ReportColumn[]
  rows: Record<string, string | number | null>[]
  totals: Record<string, string | number | null> | null
}

export type ReportMetric = {
  label: string
  value: string | number
  hint: string | null
}

export type ReportResult = {
  kind: ReportKind
  title: string
  period_label: string
  start_date: string
  end_date: string
  generated_at: string
  summary: ReportMetric[]
  sections: ReportSection[]
  notes: string[]
}
