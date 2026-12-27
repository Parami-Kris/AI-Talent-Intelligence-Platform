import { useState } from 'react'
import { ApiError, detailMessage } from '../../api/client'
import { exportTailoredResume, tailorResume } from '../../api/endpoints'
import type { Candidate, Jd, ResumeExportFormat, TailorResumeResponse } from '../../api/types'
import { ErrorBanner } from '../../components/ErrorBanner'
import { LoadingSpinner } from '../../components/LoadingSpinner'

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

// Mirrors the backend's export_filename, so the saved file is named the same
// whichever way it's downloaded.
function fileName(name: string | null | undefined, extension: string) {
  const slug = (name ?? '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  return slug ? `${slug}-tailored-resume.${extension}` : `tailored-resume.${extension}`
}

interface TailorResumePanelProps {
  jd: Jd
  candidate: Candidate
  targetRole?: string
}

export function TailorResumePanel({ jd, candidate, targetRole }: TailorResumePanelProps) {
  const [phase, setPhase] = useState<'idle' | 'loading' | 'done'>('idle')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<TailorResumeResponse | null>(null)
  const [exporting, setExporting] = useState<ResumeExportFormat | null>(null)

  const handleTailor = async () => {
    setError(null)
    setPhase('loading')
    try {
      const response = await tailorResume({ jd, candidate, target_role: targetRole })
      if (!response.tailored_resume_text) {
        setError('Could not generate a tailored resume right now. Try again in a moment.')
        setPhase('idle')
        return
      }
      setResult(response)
      setPhase('done')
    } catch (err) {
      setError(err instanceof ApiError ? detailMessage(err.detail) : 'Failed to tailor your resume.')
      setPhase('idle')
    }
  }

  const handleCopy = () => {
    if (result?.tailored_resume_text) {
      navigator.clipboard.writeText(result.tailored_resume_text).catch(() => {})
    }
  }

  const handleDownloadText = () => {
    if (!result?.tailored_resume_text) return
    saveBlob(new Blob([result.tailored_resume_text], { type: 'text/plain' }), fileName(candidate.name, 'txt'))
  }

  const handleExport = async (format: ResumeExportFormat) => {
    if (!result?.tailored_resume) return
    setError(null)
    setExporting(format)
    try {
      const blob = await exportTailoredResume(result.tailored_resume, format)
      saveBlob(blob, fileName(result.tailored_resume.name, format))
    } catch (err) {
      setError(err instanceof ApiError ? detailMessage(err.detail) : `Failed to create the .${format} file.`)
    } finally {
      setExporting(null)
    }
  }

  const buttonClass =
    'rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:hover:bg-gray-800'

  if (phase === 'done' && result) {
    return (
      <div className="space-y-3 border-t border-gray-200 pt-4 dark:border-gray-800">
        <div className="flex items-center justify-between">
          <h4 className="text-sm font-semibold">Tailored resume</h4>
          <button
            type="button"
            onClick={() => {
              setResult(null)
              setPhase('idle')
            }}
            className="text-xs font-medium text-gray-500 hover:underline"
          >
            Start over
          </button>
        </div>

        {result.summary_of_changes.length > 0 && (
          <div>
            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-gray-400">What changed</p>
            <ul className="list-inside list-disc text-xs text-gray-600 dark:text-gray-400">
              {result.summary_of_changes.map((change) => (
                <li key={change}>{change}</li>
              ))}
            </ul>
          </div>
        )}

        <pre className="max-h-96 overflow-y-auto whitespace-pre-wrap rounded-md border border-gray-200 bg-gray-50 p-3 text-xs text-gray-700 dark:border-gray-800 dark:bg-gray-950 dark:text-gray-300">
          {result.tailored_resume_text}
        </pre>

        {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={handleCopy} className={buttonClass}>
            Copy
          </button>
          {result.tailored_resume ? (
            <>
              <button
                type="button"
                disabled={exporting !== null}
                onClick={() => void handleExport('docx')}
                className={buttonClass}
              >
                {exporting === 'docx' ? 'Preparing .docx…' : 'Download .docx'}
              </button>
              <button
                type="button"
                disabled={exporting !== null}
                onClick={() => void handleExport('pdf')}
                className={buttonClass}
              >
                {exporting === 'pdf' ? 'Preparing .pdf…' : 'Download .pdf'}
              </button>
            </>
          ) : (
            // Only unstructured text came back - nothing to lay out as a document.
            <button type="button" onClick={handleDownloadText} className={buttonClass}>
              Download .txt
            </button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="border-t border-gray-200 pt-4 dark:border-gray-800">
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      <button
        type="button"
        disabled={phase === 'loading'}
        onClick={() => void handleTailor()}
        className="w-full rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Tailor my resume for this job
      </button>
      {phase === 'loading' && (
        <div className="mt-2">
          <LoadingSpinner label="Tailoring your resume…" />
        </div>
      )}
    </div>
  )
}
