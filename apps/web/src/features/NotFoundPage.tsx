import { Link } from 'react-router-dom'

export function NotFoundPage() {
  return (
    <div className="page-centre">
      <h1>Page not found</h1>
      <p className="muted">That address does not exist.</p>
      <Link to="/datasets" className="button primary">
        Go to datasets
      </Link>
    </div>
  )
}
