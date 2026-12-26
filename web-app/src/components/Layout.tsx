import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

type Theme = 'light' | 'dark'

function getInitialTheme(): Theme {
  const stored = localStorage.getItem('theme')
  if (stored === 'light' || stored === 'dark') return stored
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

function SunIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className="h-5 w-5">
      <circle cx="12" cy="12" r="4" />
      <path
        strokeLinecap="round"
        d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"
      />
    </svg>
  )
}

function MoonIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className="h-5 w-5">
      <path d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 1020.354 15.354z" />
    </svg>
  )
}

function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(getInitialTheme)

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    localStorage.setItem('theme', theme)
  }, [theme])

  return (
    <button
      type="button"
      onClick={() => setTheme((current) => (current === 'dark' ? 'light' : 'dark'))}
      aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
      title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
      className="rounded-md p-2 text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-700 dark:text-gray-400 dark:hover:bg-gray-800 dark:hover:text-gray-200"
    >
      {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
    </button>
  )
}

function navLinkClass({ isActive }: { isActive: boolean }) {
  return `rounded-md px-3 py-1.5 font-medium transition-colors ${
    isActive
      ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-300'
      : 'text-gray-500 hover:bg-gray-100 hover:text-gray-700 dark:text-gray-400 dark:hover:bg-gray-800 dark:hover:text-gray-200'
  }`
}

function AuthNav() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  if (!user) {
    return (
      <NavLink to="/login" className={navLinkClass}>
        Log in
      </NavLink>
    )
  }

  if (user.is_guest) {
    // Guest sessions are throwaway; "Log out" here would just end the demo,
    // so offer the way to a real account alongside it.
    return (
      <div className="flex items-center gap-2">
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
          Guest
        </span>
        <button
          type="button"
          onClick={() => {
            logout()
            navigate('/register')
          }}
          className="rounded-md px-3 py-1.5 font-medium text-indigo-600 hover:bg-gray-100 dark:text-indigo-400 dark:hover:bg-gray-800"
        >
          Create account
        </button>
        <button
          type="button"
          onClick={() => {
            logout()
            navigate('/login')
          }}
          className="rounded-md px-3 py-1.5 font-medium text-gray-500 hover:bg-gray-100 hover:text-gray-700 dark:text-gray-400 dark:hover:bg-gray-800 dark:hover:text-gray-200"
        >
          Exit guest
        </button>
      </div>
    )
  }

  return (
    <div className="flex items-center gap-2">
      {user.role !== 'job_seeker' && (
        <span
          className="hidden max-w-[10rem] truncate text-gray-500 dark:text-gray-400 sm:inline"
          title={user.display_name || user.email}
        >
          {user.display_name || user.email}
        </span>
      )}
      <button
        type="button"
        onClick={() => {
          logout()
          navigate('/login')
        }}
        className="rounded-md px-3 py-1.5 font-medium text-gray-500 hover:bg-gray-100 hover:text-gray-700 dark:text-gray-400 dark:hover:bg-gray-800 dark:hover:text-gray-200"
      >
        Log out
      </button>
    </div>
  )
}

export function Layout({ children }: { children: ReactNode }) {
  const { user } = useAuth()

  return (
    <div className="min-h-screen bg-gray-50 text-gray-900 dark:bg-gray-950 dark:text-gray-100">
      <header className="border-b border-gray-200 bg-white dark:border-gray-800 dark:bg-gray-900">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <Link to="/" className="text-lg font-semibold hover:opacity-80">
            AI Talent Intelligence Platform
          </Link>
          <nav className="flex items-center gap-2 text-sm">
            {(!user || user.role === 'recruiter') && (
              <>
                <NavLink to="/recruiter" end className={navLinkClass}>
                  Recruiter Dashboard
                </NavLink>
                <NavLink to="/recruiter/shortlists" className={navLinkClass}>
                  Shortlists
                </NavLink>
              </>
            )}
            {(!user || user.role === 'job_seeker') && (
              <>
                <NavLink to="/job-seeker" end className={navLinkClass}>
                  Job Seeker
                </NavLink>
                <NavLink to="/job-seeker/matches" className={navLinkClass}>
                  Job Matches
                </NavLink>
                <NavLink to="/job-seeker/my-jobs" className={navLinkClass}>
                  My Jobs
                </NavLink>
                <NavLink
                  to="/job-seeker/profile"
                  className={navLinkClass}
                  title={user ? user.display_name || user.email : undefined}
                >
                  <span className="inline-block max-w-[10rem] truncate align-bottom">
                    {user ? user.display_name || user.email : 'Profile'}
                  </span>
                </NavLink>
              </>
            )}
            <ThemeToggle />
            <AuthNav />
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
    </div>
  )
}
