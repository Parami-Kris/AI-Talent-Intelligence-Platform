import { useState } from 'react'
import type { ProfileGapResponse } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { SignInPrompt } from '../auth/SignInPrompt'
import { ProfileGapForm } from '../features/job-seeker/ProfileGapForm'
import { ProfileGapResult } from '../features/job-seeker/ProfileGapResult'

export function JobSeekerPage() {
  const { user, isLoading } = useAuth()
  const [result, setResult] = useState<ProfileGapResponse | null>(null)

  if (isLoading) return null
  if (!user) return <SignInPrompt action="analyze your resume against a job" />

  return result ? (
    <ProfileGapResult result={result} onStartOver={() => setResult(null)} />
  ) : (
    <ProfileGapForm onResult={setResult} />
  )
}
