import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'

import { ApiError, api } from '../api'
import { ExtractionDraft } from '../components/ExtractionDraft'
import { VerificationForm } from '../components/VerificationForm'
import { CloudUploadIcon, EyeIcon, SearchIcon, TrashIcon } from '../components/icons'
import {
  EmptyState,
  LoadingRows,
  Modal,
  Notice,
  Pager,
  StatusPill,
} from '../components/ui'
import { formatBytes, formatDateTime, formatDateTimeShort } from '../format'
import {
  BRANCHES,
  type Branch,
  type Extraction,
  type FormPage,
  type FormRow,
  type Page,
  type RecordStatus,
  type User,
  type VerificationResult,
} from '../types'

const PAGE_SIZE = 10
const MAX_FORM_PAGES = 4
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024
const ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/tiff', 'image/webp']
const ACCEPTED_PATTERN = /\.(png|jpe?g|tiff?|webp)$/i

type UploadsPageProps = {
  user: User
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="detail-field">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

type FormPreviewProps = {
  row: FormRow
  canDelete: boolean
  canVerify: boolean
  onClose: () => void
  onDeleted: () => void
  onVerified: (result: VerificationResult) => void
  onPagesChanged: (row: FormRow) => void
}

function FormPreview({
  row,
  canDelete,
  canVerify,
  onClose,
  onDeleted,
  onVerified,
  onPagesChanged,
}: FormPreviewProps) {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [extraction, setExtraction] = useState<Extraction | null>(null)
  const [extractionLoading, setExtractionLoading] = useState(true)
  const [extracting, setExtracting] = useState(false)
  const [extractionError, setExtractionError] = useState<string | null>(null)
  const [pages, setPages] = useState<FormPage[]>(row.pages ?? [])
  const [pageIndex, setPageIndex] = useState(0)
  const [addingPage, setAddingPage] = useState(false)
  const pageInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    setPages(row.pages ?? [])
    setPageIndex(0)
  }, [row.form_id])

  useEffect(() => {
    let active = true
    let objectUrl: string | null = null
    const pending =
      pageIndex === 0 ? api.formBlob(row.form_id) : api.formPageBlob(row.form_id, pageIndex)
    pending
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob)
        if (active) {
          setUrl(objectUrl)
        } else {
          URL.revokeObjectURL(objectUrl)
        }
      })
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof ApiError ? cause.message : 'Could not load the scan.')
        }
      })
    return () => {
      active = false
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl)
      }
    }
  }, [row.form_id, pageIndex])

  useEffect(() => {
    let active = true
    setExtraction(null)
    setExtractionError(null)
    setExtractionLoading(true)
    api
      .formExtraction(row.form_id)
      .then((result) => {
        if (active) {
          setExtraction(result)
          setExtractionLoading(false)
        }
      })
      .catch((cause: unknown) => {
        if (!active) {
          return
        }
        if (!(cause instanceof ApiError && cause.status === 404)) {
          setExtractionError(
            cause instanceof ApiError ? cause.message : 'Could not load the extraction draft.',
          )
        }
        setExtractionLoading(false)
      })
    return () => {
      active = false
    }
  }, [row.form_id])

  const runExtraction = async () => {
    setExtracting(true)
    setExtractionError(null)
    try {
      setExtraction(await api.extractForm(row.form_id))
    } catch (cause) {
      setExtractionError(
        cause instanceof ApiError ? cause.message : 'Could not extract the form.',
      )
    } finally {
      setExtracting(false)
    }
  }

  const addPage = async (file: File) => {
    if (!ACCEPTED_TYPES.includes(file.type) && !ACCEPTED_PATTERN.test(file.name)) {
      setError('Choose a PNG, JPEG, TIFF or WebP image of the next page.')
      return
    }
    if (file.size === 0 || file.size > MAX_UPLOAD_BYTES) {
      setError('The page must be a non-empty image of 25 MB or smaller.')
      return
    }
    setAddingPage(true)
    setError(null)
    try {
      const updated = await api.appendFormPage(row.form_id, file)
      setPages(updated.pages)
      setPageIndex(updated.page_count - 1)
      onPagesChanged(updated)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not add the page.')
    } finally {
      setAddingPage(false)
    }
  }

  const remove = async () => {
    setDeleting(true)
    setError(null)
    try {
      await api.deleteForm(row.form_id)
      onDeleted()
      onClose()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not delete the form.')
      setConfirming(false)
      setDeleting(false)
    }
  }

  return (
    <Modal
      title={row.original_filename}
      subtitle={`${row.form_id} · uploaded ${formatDateTime(row.created_at)}`}
      onClose={onClose}
      wide
      footer={
        confirming ? (
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setConfirming(false)}
              disabled={deleting}
            >
              Keep upload
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void remove()}
              disabled={deleting}
            >
              {deleting ? 'Closing…' : 'Confirm close'}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn btn-ghost" onClick={onClose}>
              Close
            </button>
            {canDelete && (
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => setConfirming(true)}
                disabled={deleting}
              >
                <TrashIcon size={15} />
                Close upload
              </button>
            )}
          </>
        )
      }
    >
      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}

      {confirming && (
        <div className="confirm-banner" role="alert">
          <strong>Close this uploaded form?</strong>
          <span>The image and extraction history are kept for audit.</span>
        </div>
      )}

      <div className="page-tabs" role="tablist" aria-label="Form pages">
        {pages.map((page) => (
          <button
            key={page.index}
            type="button"
            role="tab"
            aria-selected={page.index === pageIndex}
            className={`page-tab${page.index === pageIndex ? ' active' : ''}`}
            onClick={() => setPageIndex(page.index)}
          >
            Page {page.index + 1}
          </button>
        ))}
        {canVerify && (
          <>
            <input
              ref={pageInputRef}
              type="file"
              accept={ACCEPTED_TYPES.join(',')}
              hidden
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) {
                  void addPage(file)
                }
                event.target.value = ''
              }}
            />
            <button
              type="button"
              className="btn btn-ghost btn-sm add-page-btn"
              onClick={() => pageInputRef.current?.click()}
              disabled={addingPage || pages.length >= MAX_FORM_PAGES}
            >
              {addingPage ? 'Adding page...' : 'Add page'}
            </button>
          </>
        )}
      </div>

      <div className="form-preview-layout">
        <div className="form-preview">
          {url ? (
            <img
              src={url}
              alt={`Scanned form ${pages[pageIndex]?.original_filename ?? row.original_filename}`}
            />
          ) : (
            <span className="muted">
              {error ? 'The scan could not be shown.' : 'Loading the scan...'}
            </span>
          )}
        </div>

        <section className="extraction-card" aria-label="Verification">
          <div className="extraction-head">
            <div>
              <h3>{canVerify ? 'Verify the 45 fields' : 'Extracted draft'}</h3>
              <span className="panel-note">
                {canVerify
                  ? 'Check against the scan, correct, then approve or reject'
                  : 'Machine-read values · read-only'}
              </span>
            </div>
            {row.status === 'draft' && (
              <button
                className="btn btn-primary btn-sm"
                onClick={runExtraction}
                disabled={extracting || extractionLoading}
              >
                {extracting ? 'Extracting…' : extraction ? 'Re-run extraction' : 'Extract fields'}
              </button>
            )}
          </div>
          {extractionError && (
            <Notice tone="error" onDismiss={() => setExtractionError(null)}>
              {extractionError}
            </Notice>
          )}
          {extractionLoading ? (
            <p className="extraction-empty">Loading extraction…</p>
          ) : canVerify ? (
            <VerificationForm
              key={`${row.form_id}-${extraction?.id ?? 'manual'}`}
              row={row}
              extraction={extraction}
              onVerified={onVerified}
            />
          ) : extraction ? (
            <ExtractionDraft extraction={extraction} />
          ) : (
            !extractionError && (
              <p className="extraction-empty">
                No extraction yet for this upload. Extract fields to create the first draft.
              </p>
            )
          )}
          {!canVerify && row.status === 'draft' && (
            <p className="extraction-note">
              Only the uploader can verify and approve this form.
            </p>
          )}
          {row.status === 'approved' && (
            <p className="extraction-note">
              Approved · the verified values were saved to Customers.
            </p>
          )}
          {row.status === 'rejected' && (
            <p className="extraction-note">
              Rejected · no customer record was created.
            </p>
          )}
        </section>
      </div>

      <div className="detail-headline">
        <div>
          <span className="detail-label">Status</span>
          <StatusPill status={row.status} />
        </div>
        <div>
          <span className="detail-label">Branch</span>
          <strong>{row.branch}</strong>
        </div>
        <div>
          <span className="detail-label">Size</span>
          <strong>{formatBytes(row.size_bytes)}</strong>
        </div>
      </div>

      <div className="detail-grid">
        <Field label="Form ID" value={row.form_id} />
        <Field label="Original file" value={row.original_filename} />
        <Field label="Uploaded by" value={row.owner_name ?? '—'} />
        <Field label="Content type" value={row.content_type} />
        <Field
          label="Training pool"
          value={row.training_consent ? 'Consent given' : 'Not opted in'}
        />
        <Field label="Pages" value={String(pages.length)} />
      </div>
    </Modal>
  )
}

export function UploadsPage({ user }: UploadsPageProps) {
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [branch, setBranch] = useState<Branch | ''>('')
  const [status, setStatus] = useState<RecordStatus | ''>('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<Page<FormRow> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [trainingConsent, setTrainingConsent] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [selected, setSelected] = useState<FormRow | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    setPage(1)
  }, [debouncedSearch, branch, status])

  const load = useCallback(async () => {
    setError(null)
    try {
      const result = await api.forms({
        search: debouncedSearch,
        branch,
        status,
        page,
        limit: PAGE_SIZE,
      })
      setData(result)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load uploads.')
    }
  }, [debouncedSearch, branch, status, page])

  useEffect(() => {
    void load()
  }, [load])

  const upload = async (files: File[]) => {
    setError(null)
    setNotice(null)
    if (files.length === 0) {
      return
    }
    if (files.length > MAX_FORM_PAGES) {
      setError(`A form can have at most ${MAX_FORM_PAGES} pages.`)
      return
    }
    for (const file of files) {
      if (!ACCEPTED_TYPES.includes(file.type) && !ACCEPTED_PATTERN.test(file.name)) {
        setError('Choose PNG, JPEG, TIFF or WebP images of the scanned form pages.')
        return
      }
      if (file.size === 0) {
        setError('One of the files is empty.')
        return
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        setError('Each scanned page must be 25 MB or smaller.')
        return
      }
    }

    const [primary, ...extraPages] = files
    setUploading(true)
    try {
      let row = await api.uploadForm(primary, trainingConsent)
      setTrainingConsent(false)
      let pageWarning: string | null = null
      for (const extra of extraPages) {
        try {
          row = await api.appendFormPage(row.form_id, extra)
        } catch (cause) {
          pageWarning =
            cause instanceof ApiError ? cause.message : 'Could not add a page.'
          break
        }
      }
      if (row.duplicate) {
        setNotice(`${row.form_id} was already uploaded - showing the existing form.`)
      } else {
        try {
          const extraction = await api.extractForm(row.form_id)
          setNotice(
            `${row.form_id} uploaded with ${row.page_count} page(s) and extracted (attempt ${extraction.attempt}). Human verification is still required.`,
          )
        } catch (cause) {
          const detail = cause instanceof ApiError ? cause.message : 'extraction failed.'
          setError(
            `${row.form_id} was uploaded, but extraction did not complete: ${detail} Open the form to retry.`,
          )
        }
      }
      if (pageWarning) {
        setError(`${row.form_id}: ${pageWarning}`)
      }
      if (page === 1) {
        await load()
      } else {
        setPage(1)
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not upload the form.')
    } finally {
      setUploading(false)
    }
  }

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragOver(false)
    const files = Array.from(event.dataTransfer.files ?? [])
    if (files.length > 0) {
      void upload(files)
    }
  }

  const canDeleteSelected =
    selected !== null && (user.role === 'admin' || selected.owner_id === user.id)
  const canVerifySelected =
    selected !== null && selected.owner_id === user.id && selected.status === 'draft'

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-line">
            <h1>Uploads</h1>
            <span className={`scope-badge ${user.role === 'admin' ? 'admin' : 'user'}`}>
              {user.role === 'admin' ? 'All branches' : 'Your uploads only'}
            </span>
          </div>
          <p>
            {user.role === 'admin'
              ? 'Every scanned form uploaded across the four branches, newest first.'
              : 'Scanned forms you uploaded from your branch, newest first.'}
          </p>
        </div>
      </div>

      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}
      {notice && (
        <Notice tone="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Notice>
      )}

      <section className="panel">
        <div className="panel-heading">
          <h2>Add a scanned form</h2>
          <span className="panel-note">One page per upload · extracted automatically</span>
        </div>

        <label className="checkbox-field consent-field">
          <input
            type="checkbox"
            checked={trainingConsent}
            disabled={uploading}
            onChange={(event) => setTrainingConsent(event.target.checked)}
          />
          <span>Allow this scan in the local training pool (optional)</span>
        </label>
        <p className="panel-note consent-note">
          When checked and you approve this form, the verified values and small field crops
          are stored encrypted for administrator review in the local training pool. No
          external service is used. Ask an administrator to erase samples if you change
          your mind.
        </p>

        <div
          className={`dropzone${dragOver ? ' over' : ''}${uploading ? ' busy' : ''}`}
          role="button"
          tabIndex={0}
          aria-label="Upload a scanned form"
          aria-disabled={uploading}
          onClick={() => {
            if (!uploading) {
              inputRef.current?.click()
            }
          }}
          onKeyDown={(event) => {
            if (uploading) {
              return
            }
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              inputRef.current?.click()
            }
          }}
          onDragOver={(event) => {
            event.preventDefault()
            setDragOver(true)
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
        >
          <span className="dropzone-icon">
            <CloudUploadIcon size={26} />
          </span>
          <strong>{uploading ? 'Uploading and extracting the scan...' : 'Drop scanned form pages here'}</strong>
          <span>
            or click to choose PNG, JPEG, TIFF or WebP images (page 01 first, up to{' '}
            {MAX_FORM_PAGES} pages) - 25 MB each
          </span>
          <span className="dropzone-branch">
            {user.branch ? (
              <>
                Branch is taken from your profile: <strong>{user.branch}</strong>
              </>
            ) : (
              'No branch is assigned to your account — an administrator must set one first.'
            )}
          </span>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED_TYPES.join(',')}
            multiple
            hidden
            onChange={(event) => {
              const files = Array.from(event.target.files ?? [])
              if (files.length > 0) {
                void upload(files)
              }
              event.target.value = ''
            }}
          />
        </div>
      </section>

      <section className="panel">
        <div className="toolbar">
          <div className="table-search">
            <SearchIcon />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search form ID or file name"
              aria-label="Search uploads"
            />
          </div>

          <select
            className="select"
            value={branch}
            onChange={(event) => setBranch(event.target.value as Branch | '')}
            aria-label="Filter by branch"
          >
            <option value="">All branches</option>
            {BRANCHES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>

          <select
            className="select"
            value={status}
            onChange={(event) => setStatus(event.target.value as RecordStatus | '')}
            aria-label="Filter by status"
          >
            <option value="">All statuses</option>
            <option value="draft">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>

          {(debouncedSearch !== '' || branch !== '' || status !== '') && (
            <button
              type="button"
              className="btn btn-ghost btn-sm clear-filters"
              onClick={() => {
                setSearch('')
                setBranch('')
                setStatus('')
              }}
            >
              Clear filters
            </button>
          )}
        </div>

        <div className="table-wrap">
          <table className="table form-table">
            <thead>
              <tr>
                <th>Form</th>
                <th>Branch</th>
                <th className="col-hide-narrow">Size</th>
                <th className="col-hide-narrow">Uploaded</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            {data === null ? (
              <LoadingRows columns={6} />
            ) : (
              <tbody>
                {data.items.map((row) => (
                  <tr key={row.id}>
                    <td className="form-cell">
                      <span className="cell-id mono">{row.form_id}</span>
                      <span className="cell-name">
                        {user.role === 'admin' && row.owner_name
                          ? `${row.original_filename} · ${row.owner_name}`
                          : row.original_filename}
                      </span>
                    </td>
                    <td>{row.branch}</td>
                    <td className="col-hide-narrow nowrap">{formatBytes(row.size_bytes)}</td>
                    <td className="col-hide-narrow nowrap">
                      {formatDateTimeShort(row.created_at)}
                    </td>
                    <td>
                      <StatusPill status={row.status} />
                    </td>
                    <td className="cell-action">
                      <button
                        className="link-btn with-icon"
                        onClick={() => setSelected(row)}
                        aria-label={`Preview ${row.form_id}`}
                      >
                        <EyeIcon size={14} /> View
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            )}
          </table>
        </div>

        {data !== null && data.items.length === 0 && (
          <EmptyState
            title={
              debouncedSearch || branch || status ? 'No matching uploads' : 'No forms uploaded yet'
            }
            hint={
              debouncedSearch || branch || status
                ? 'Try a different search term or clear the filters.'
                : 'Drop a scanned account-opening form above to start the workflow.'
            }
          />
        )}

        {data !== null && data.total > 0 && (
          <Pager page={data.page} pages={data.pages} total={data.total} onChange={setPage} />
        )}
      </section>

      {selected && (
        <FormPreview
          row={selected}
          canDelete={canDeleteSelected}
          canVerify={canVerifySelected}
          onClose={() => setSelected(null)}
          onDeleted={() => {
            setSelected(null)
            void load()
          }}
          onPagesChanged={(updated) => {
            setSelected(updated)
            void load()
          }}
          onVerified={(result) => {
            setSelected(null)
            setError(null)
            if (result.customer) {
              setNotice(
                `${result.form.form_id} approved and saved as ${result.customer.customer_id}.`,
              )
            } else {
              setNotice(`${result.form.form_id} rejected. No customer record was created.`)
            }
            void load()
          }}
        />
      )}
    </>
  )
}
