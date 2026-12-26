import { useState } from 'react'
import { ApiError, detailMessage } from '../api/client'
import type { UserRole } from '../api/types'
import { ErrorBanner } from '../components/ErrorBanner'
import { useAuth } from './AuthContext'

const ROLE_LABELS: Record<UserRole, string> = {
  recruiter: 'Try as a guest recruiter',
  job_seeker: 'Try as a guest job seeker',
}

interface GuestLoginButtonsProps {
  roles?: UserRole[]
  // Called after the guest session is stored - callers decide whether to
  // navigate (login page) or just re-render in place (inline sign-in prompts).
  onSuccess?: (role: UserRole) => void
}

export function GuestLoginButtons({ roles = ['recruiter', 'job_seeker'], onSuccess }: GuestLoginButtonsProps) {
  const { loginAsGuest } = useAuth()
  const [pendingRole, setPendingRole] = useState<UserRole | null>(null)
  const [error, setError] = useState<string | null>(null)

  const handleClick = async (role: UserRole) => {
    setError(null)
    setPendingRole(role)
    try {
      await loginAsGuest(role)
      onSuccess?.(role)
    } catch (err) {
      setError(err instanceof ApiError ? detailMessage(err.detail) : 'Could not start a guest session.')
    } finally {
      setPendingRole(null)
    }
  }

  return (
    <div className="space-y-2">
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {roles.map((role) => (
        <button
          key={role}
          type="button"
          disabled={pendingRole !== null}
          onClick={() => void handleClick(role)}
          className="w-full rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
        >
          {pendingRole === role ? 'Starting guest session…' : ROLE_LABELS[role]}
        </button>
      ))}
      <p className="text-xs text-gray-500 dark:text-gray-400">
        Guest sessions last 24 hours and have lower usage limits. Create an account any time to keep your work.
      </p>
    </div>
  )
}
