import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useSession } from '../features/auth/useSession'
import { AppShell } from './layout/AppShell'

/**
 * The gate for every signed-in route.
 *
 * While the session is being checked we show a placeholder rather than
 * bouncing to the sign-in page, otherwise a refresh would flash the login
 * screen before the cookie is validated.
 */
export function RequireAuth() {
  const session = useSession()
  const location = useLocation()

  if (session.isPending) {
    return (
      <div className="page-centre">
        <div className="spinner" aria-hidden="true" />
        <p className="muted">Checking your session…</p>
      </div>
    )
  }

  if (session.isError || !session.data) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }

  return <AppShell />
}

export function RequireAnonymous() {
  const session = useSession()

  if (session.isPending) {
    return (
      <div className="page-centre">
        <div className="spinner" aria-hidden="true" />
      </div>
    )
  }

  if (session.data) {
    return <Navigate to="/datasets" replace />
  }

  return <Outlet />
}
