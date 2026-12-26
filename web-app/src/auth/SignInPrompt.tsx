import { Link, useLocation } from 'react-router-dom'
import { GuestLoginButtons } from './GuestLoginButtons'

// Shown in place of an AI-backed action on a page that logged-out visitors can
// still browse: resume parsing and analysis need an account (guest is fine),
// since each call spends shared LLM quota.
export function SignInPrompt({ action }: { action: string }) {
  const location = useLocation()

  return (
    <div className="mx-auto max-w-sm space-y-4 rounded-lg border border-gray-200 bg-white p-6 dark:border-gray-800 dark:bg-gray-900">
      <p className="text-sm text-gray-700 dark:text-gray-300">
        <Link
          to="/login"
          state={{ from: location }}
          className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
        >
          Log in
        </Link>{' '}
        or continue as a guest to {action}.
      </p>
      {/* No navigation on success - the page re-renders with the new session in place. */}
      <GuestLoginButtons roles={['job_seeker']} />
    </div>
  )
}
