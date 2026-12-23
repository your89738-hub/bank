import { useEffect, useRef, useState } from 'react'

import { Modal, Notice } from './ui'

type CameraScanProps = {
  maxPages: number
  onCapture: (files: File[]) => void
  onClose: () => void
}

/**
 * Direct camera capture (getUserMedia) instead of a file picker.
 *
 * Requires HTTPS or localhost and the user's camera permission. Captured pages are
 * PNG files held in memory only; they are uploaded immediately when the user confirms.
 */
export function CameraScan({ maxPages, onCapture, onClose }: CameraScanProps) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [ready, setReady] = useState(false)
  const [captured, setCaptured] = useState<File[]>([])

  useEffect(() => {
    let cancelled = false
    const media = navigator.mediaDevices
    if (!media?.getUserMedia) {
      setError(
        'This browser cannot access a camera. Open the app over HTTPS in a camera-capable browser.',
      )
      return
    }
    media
      .getUserMedia({
        video: {
          facingMode: { ideal: 'environment' },
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
        audio: false,
      })
      .then((stream) => {
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop())
          return
        }
        streamRef.current = stream
        if (videoRef.current) {
          videoRef.current.srcObject = stream
          void videoRef.current.play()
        }
      })
      .catch((cause: unknown) => {
        if (cancelled) {
          return
        }
        const name = cause instanceof DOMException ? cause.name : ''
        setError(
          name === 'NotAllowedError'
            ? 'Camera permission was denied. Allow the camera in the browser and try again.'
            : 'Could not start the camera on this device.',
        )
      })
    return () => {
      cancelled = true
      streamRef.current?.getTracks().forEach((track) => track.stop())
      streamRef.current = null
    }
  }, [])

  const capture = async () => {
    const video = videoRef.current
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) {
      setError('The camera is not ready yet; wait a moment and try again.')
      return
    }
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    canvas.getContext('2d')?.drawImage(video, 0, 0)
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob((result) => resolve(result), 'image/png'),
    )
    if (blob === null) {
      setError('Could not capture this frame; try again.')
      return
    }
    setError(null)
    setCaptured((previous) => {
      if (previous.length >= maxPages) {
        return previous
      }
      const file = new File([blob], `scan-${Date.now()}-${previous.length + 1}.png`, {
        type: 'image/png',
      })
      return [...previous, file]
    })
  }

  const uploadLabel =
    captured.length > 1 ? `Upload ${captured.length} pages` : 'Upload page'

  return (
    <Modal
      title="Scan with camera"
      subtitle="Page 01 first; add page 04 after it if needed"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Close
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={capture}
            disabled={!ready || captured.length >= maxPages}
          >
            Capture page
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onCapture(captured)}
            disabled={captured.length === 0}
          >
            {uploadLabel}
          </button>
        </>
      }
    >
      {error && (
        <Notice tone="error" onDismiss={() => setError(null)}>
          {error}
        </Notice>
      )}
      <div className="camera-stage">
        <video
          ref={videoRef}
          muted
          playsInline
          onLoadedMetadata={() => setReady(true)}
          aria-label="Camera preview"
        />
      </div>
      <div className="camera-captured" aria-live="polite">
        {captured.length === 0 ? (
          <span className="muted">No page captured yet.</span>
        ) : (
          <>
            <strong>{captured.length} page(s) captured</strong>
            <span className="muted">
              {captured.map((file) => file.name).join(', ')}
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setCaptured((previous) => previous.slice(0, -1))}
            >
              Retake last
            </button>
          </>
        )}
        <span className="muted">
          Up to {maxPages} pages per form. Nothing is uploaded until you press Upload.
        </span>
      </div>
    </Modal>
  )
}
