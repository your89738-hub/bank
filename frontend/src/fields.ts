import { formatDate, formatKyat } from './format'
import type { ExtractedFieldValues } from './types'

/** Shared 45-field M CB metadata (D10, extended by D48). */
export type FieldKey = keyof ExtractedFieldValues

export const FIELD_ORDER: FieldKey[] = [
  'full_name',
  'nrc_number',
  'date_of_birth',
  'phone_number',
  'address',
  'branch',
  'account_type',
  'initial_deposit',
  'form_date',
  'currency',
  'product_name',
  'account_type_2',
  'account_type_3',
  'father_name',
  'gender',
  'marital_status',
  'nationality',
  'email',
  'passport_number',
  'passport_expiry_place',
  'visa_expiry_date',
  'education',
  'permanent_address',
  'occupation',
  'sector',
  'company_name',
  'designation',
  'source_of_income',
  'estimated_annual_income',
  'minor_name',
  'minor_nrc',
  'minor_date_of_birth',
  'minor_relationship',
  'nominee_name',
  'nominee_account_number',
  'nominee_nrc',
  'nominee_mobile',
  'nominee_address',
  'nominee_relationship',
  'introducer_name',
  'introducer_nrc',
  'introducer_account_number',
  'introducer_2_name',
  'introducer_2_nrc',
  'introducer_2_account_number',
]

export const FIELD_LABELS: Record<FieldKey, string> = {
  full_name: 'Full name',
  nrc_number: 'NRC number',
  date_of_birth: 'Date of birth',
  phone_number: 'Phone number',
  address: 'Address',
  branch: 'Branch',
  account_type: 'Account type',
  initial_deposit: 'Initial deposit',
  form_date: 'Form date',
  currency: 'Currency',
  product_name: 'Product name',
  account_type_2: 'Account type 2',
  account_type_3: 'Account type 3',
  father_name: "Father's name",
  gender: 'Gender',
  marital_status: 'Marital status',
  nationality: 'Nationality',
  email: 'E-mail address',
  passport_number: 'Passport number',
  passport_expiry_place: 'Passport expiry date/place',
  visa_expiry_date: 'Visa expiry date',
  education: 'Education',
  permanent_address: 'Permanent address',
  occupation: 'Occupation',
  sector: 'Sector',
  company_name: 'Company/organization name',
  designation: 'Designation',
  source_of_income: 'Source of income',
  estimated_annual_income: 'Estimated annual income',
  minor_name: 'Minor name',
  minor_nrc: 'Minor NRC',
  minor_date_of_birth: 'Minor date of birth',
  minor_relationship: 'Minor relationship',
  nominee_name: 'Nominee name',
  nominee_account_number: 'Nominee account number',
  nominee_nrc: 'Nominee NRC',
  nominee_mobile: 'Nominee mobile',
  nominee_address: 'Nominee address',
  nominee_relationship: 'Nominee relationship',
  introducer_name: 'Introducer name',
  introducer_nrc: 'Introducer NRC',
  introducer_account_number: 'Introducer account number',
  introducer_2_name: 'Introducer 2 name',
  introducer_2_nrc: 'Introducer 2 NRC',
  introducer_2_account_number: 'Introducer 2 account number',
}

export type FieldGroup = {
  id: string
  title: string
  fields: FieldKey[]
}

/** The grouped sections shown on the verification screen and customer detail. */
export const FIELD_GROUPS: FieldGroup[] = [
  {
    id: 'identity',
    title: 'Identity and account',
    fields: [
      'full_name',
      'nrc_number',
      'date_of_birth',
      'phone_number',
      'address',
      'branch',
      'account_type',
      'initial_deposit',
      'form_date',
      'currency',
      'product_name',
      'account_type_2',
      'account_type_3',
    ],
  },
  {
    id: 'personal',
    title: 'Personal and contact',
    fields: [
      'father_name',
      'gender',
      'marital_status',
      'nationality',
      'email',
      'passport_number',
      'passport_expiry_place',
      'visa_expiry_date',
      'education',
      'permanent_address',
    ],
  },
  {
    id: 'employment',
    title: 'Employment and income',
    fields: [
      'occupation',
      'sector',
      'company_name',
      'designation',
      'source_of_income',
      'estimated_annual_income',
    ],
  },
  {
    id: 'minor',
    title: 'Minor',
    fields: ['minor_name', 'minor_nrc', 'minor_date_of_birth', 'minor_relationship'],
  },
  {
    id: 'nominee',
    title: 'Nominee',
    fields: [
      'nominee_name',
      'nominee_account_number',
      'nominee_nrc',
      'nominee_mobile',
      'nominee_address',
      'nominee_relationship',
    ],
  },
  {
    id: 'introducers',
    title: 'Introducers',
    fields: [
      'introducer_name',
      'introducer_nrc',
      'introducer_account_number',
      'introducer_2_name',
      'introducer_2_nrc',
      'introducer_2_account_number',
    ],
  },
]

/** Required for a passing draft and for approval (D48). */
export const REQUIRED_FIELDS: FieldKey[] = [
  'full_name',
  'nrc_number',
  'date_of_birth',
  'phone_number',
  'address',
  'account_type',
]

export const DATE_FIELDS: FieldKey[] = [
  'date_of_birth',
  'form_date',
  'minor_date_of_birth',
]

export const LONG_TEXT_FIELDS: FieldKey[] = [
  'address',
  'permanent_address',
  'nominee_address',
]

export const ENUM_OPTIONS: Partial<Record<FieldKey, readonly string[]>> = {
  account_type: ['Savings', 'Current', 'Call'],
  account_type_2: ['Savings', 'Current', 'Call'],
  account_type_3: ['Savings', 'Current', 'Call'],
  currency: ['MMK', 'FCY'],
  gender: ['Male', 'Female'],
  marital_status: ['Single', 'Married', 'Other'],
  nationality: ['Myanmar', 'Other'],
  education: ['Undergraduate', 'Graduate', 'Post Graduate', 'Other'],
  occupation: [
    'Employed',
    'Self-employed',
    'Student',
    'Business Person',
    'Retired',
    'Government Service',
    'Dependent/Housewife',
    'Other',
  ],
  source_of_income: ['Salary', 'Commission', 'Sale of Asset', 'Investment', 'Other'],
  estimated_annual_income: ['<1 Mil', '1-5 Mil', '5-10 Mil', '10-25 Mil', '> 25 Mil'],
}

export const FIELD_MAX_LENGTHS: Partial<Record<FieldKey, number>> = {
  full_name: 120,
  nrc_number: 40,
  phone_number: 15,
  address: 250,
  product_name: 120,
  father_name: 120,
  email: 254,
  passport_number: 40,
  passport_expiry_place: 120,
  visa_expiry_date: 60,
  permanent_address: 250,
  sector: 120,
  company_name: 120,
  designation: 120,
  minor_name: 120,
  minor_nrc: 40,
  minor_relationship: 60,
  nominee_name: 120,
  nominee_account_number: 40,
  nominee_nrc: 40,
  nominee_mobile: 20,
  nominee_address: 250,
  nominee_relationship: 60,
  introducer_name: 120,
  introducer_nrc: 40,
  introducer_account_number: 40,
  introducer_2_name: 120,
  introducer_2_nrc: 40,
  introducer_2_account_number: 40,
}

/** Machine-read on the real M CB template (D48). */
export const MACHINE_FIELDS: FieldKey[] = [
  'date_of_birth',
  'form_date',
  'account_type',
  'account_type_2',
  'account_type_3',
  'currency',
  'gender',
  'marital_status',
  'nationality',
  'education',
  'occupation',
  'source_of_income',
  'estimated_annual_income',
  'minor_date_of_birth',
]

export const PROVISIONAL_MACHINE_FIELDS: FieldKey[] = ['phone_number', 'initial_deposit']
export const LOW_CONFIDENCE_THRESHOLD = 0.75
export const MAX_DEPOSIT_MMK = 1_000_000_000
export const PHONE_PATTERN = /^(?:09|\+?959)\d{7,9}$/
export const NRC_PATTERN = /^\d{1,2}\/[^\s/()]{1,12}\([^\s/()]{1,4}\)\d{6}$/

export function isMachineCapable(
  field: FieldKey,
  templateVersion: string | null | undefined,
): boolean {
  if (MACHINE_FIELDS.includes(field)) {
    return true
  }
  return templateVersion === 'v1-provisional' && PROVISIONAL_MACHINE_FIELDS.includes(field)
}

export function isRequiredField(field: FieldKey): boolean {
  return REQUIRED_FIELDS.includes(field)
}

export function isMultiLineField(field: FieldKey): boolean {
  return LONG_TEXT_FIELDS.includes(field)
}

export function missingHint(field: FieldKey, templateVersion?: string | null): string {
  if (field === 'branch') {
    return 'Fixed from uploader'
  }
  if (field === 'nrc_number') {
    return 'Letters entered at verification'
  }
  if (field === 'initial_deposit' && !isMachineCapable(field, templateVersion)) {
    return 'Optional — enter if needed'
  }
  if (isMachineCapable(field, templateVersion)) {
    return 'Not recognised'
  }
  return 'Entered at verification'
}

export function displayFieldValue(field: FieldKey, value: unknown): string {
  if (value === null || value === undefined || value === '') {
    return ''
  }
  if (field === 'initial_deposit') {
    return formatKyat(Number(value))
  }
  if (DATE_FIELDS.includes(field)) {
    const text = String(value)
    // Masked list rows may carry a non-ISO date string; show it as stored.
    return /^\d{4}-\d{2}-\d{2}$/.test(text) ? formatDate(text) : text
  }
  return String(value)
}
