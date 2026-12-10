import {
  Activity,
  AlertTriangle,
  Clock,
  Database,
  Globe,
  History,
  LogOut,
  Menu,
  Rss,
  Settings,
  X,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: Activity, end: true },
  { to: '/sources', label: 'Sources', icon: Globe },
  { to: '/records', label: 'Records', icon: Database },
  { to: '/rss-feeds', label: 'RSS feeds', icon: Rss },
  { to: '/scheduler', label: 'Scheduler', icon: Clock },
  { to: '/runs', label: 'Collection runs', icon: History },
  { to: '/errors', label: 'Error logs', icon: AlertTriangle },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function Layout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)

  const navContent = (
    <div className="flex h-full flex-col justify-between bg-white">
      <div>
        <div className="flex h-14 items-center justify-between border-b border-zinc-200 px-5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-6 w-6 items-center justify-center rounded-md bg-teal-700 text-xs font-semibold text-white">
              FW
            </span>
            <span className="text-sm font-semibold tracking-tight text-zinc-900">FeedWatch</span>
          </div>
          <button
            type="button"
            aria-label="Close navigation menu"
            onClick={() => setMobileOpen(false)}
            className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-100 lg:hidden"
          >
            <X className="h-4 w-4" strokeWidth={1.5} />
          </button>
        </div>

        <nav aria-label="Primary navigation" className="p-3">
          <ul className="space-y-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  end={end}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    `flex h-9 items-center gap-2.5 rounded-lg px-3 text-sm transition-colors ${
                      isActive
                        ? 'bg-zinc-100 font-medium text-zinc-900 ring-1 ring-inset ring-zinc-200'
                        : 'text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900'
                    }`
                  }
                >
                  <Icon className="h-4 w-4 shrink-0 text-zinc-500" strokeWidth={1.5} />
                  <span>{label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </div>

      <div className="border-t border-zinc-200 p-4">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-zinc-900">{user?.username}</p>
            <p className="truncate text-xs text-zinc-500">{user?.email}</p>
          </div>
          <button
            type="button"
            onClick={() => void logout()}
            title="Sign out"
            aria-label="Sign out"
            className="rounded-lg border border-zinc-200 p-2 text-zinc-600 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
          >
            <LogOut className="h-4 w-4" strokeWidth={1.5} />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="flex min-h-screen bg-zinc-50 text-zinc-900">
      {/* Desktop sidebar */}
      <aside className="hidden w-60 shrink-0 border-r border-zinc-200 bg-white lg:block">
        <div className="sticky top-0 h-screen">{navContent}</div>
      </aside>

      {/* Mobile drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-zinc-900/40"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-50 w-64 max-w-[80vw] border-r border-zinc-200 bg-white">
            {navContent}
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile header */}
        <header className="flex h-14 items-center justify-between border-b border-zinc-200 bg-white px-4 lg:hidden">
          <button
            type="button"
            aria-label="Open navigation menu"
            onClick={() => setMobileOpen(true)}
            className="rounded-md p-2 text-zinc-600 hover:bg-zinc-100"
          >
            <Menu className="h-5 w-5" strokeWidth={1.5} />
          </button>
          <span className="text-sm font-semibold text-zinc-900">FeedWatch</span>
          <div className="w-9" />
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  )
}
