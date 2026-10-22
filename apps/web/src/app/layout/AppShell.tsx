import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useLogout, useSession } from '../../features/auth/useSession'

export function AppShell() {
  const session = useSession()
  const logout = useLogout()
  const navigate = useNavigate()

  const user = session.data

  async function signOut() {
    await logout.mutateAsync()
    navigate('/login', { replace: true })
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Dashboard</span>
        </div>

        <nav className="app-nav" aria-label="Main">
          <NavLink to="/datasets" className={({ isActive }) => (isActive ? 'active' : '')}>
            Datasets
          </NavLink>
          <NavLink to="/dashboards" className={({ isActive }) => (isActive ? 'active' : '')}>
            Dashboards
          </NavLink>
        </nav>

        <div className="app-header-right">
          {user ? (
            <>
              <span className="workspace-chip" title={user.tenant.name}>
                {user.tenant.name}
              </span>
              <span className="user-email">{user.email}</span>
              <button
                type="button"
                className="button ghost"
                onClick={signOut}
                disabled={logout.isPending}
              >
                Sign out
              </button>
            </>
          ) : null}
        </div>
      </header>

      <main className="app-main">
        <Outlet />
      </main>
    </div>
  )
}
