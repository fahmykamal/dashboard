import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage } from '../../lib/api/client'
import { useRegister } from './useSession'

export function SignupPage() {
  const register = useRegister()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [workspaceName, setWorkspaceName] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    try {
      await register.mutateAsync({
        email,
        password,
        name,
        workspace_name: workspaceName || undefined,
      })
      navigate('/datasets', { replace: true })
    } catch {
      // The error is rendered from the mutation state below.
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="brand brand-large">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Dashboard</span>
        </div>
        <h1>Create your workspace</h1>
        <p className="muted">Your workspace keeps your datasets private to you.</p>

        <form onSubmit={submit} className="stack">
          <label className="field">
            <span>Your name</span>
            <input
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              autoComplete="name"
              required
              autoFocus
            />
          </label>

          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              required
            />
          </label>

          <label className="field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="new-password"
              required
              minLength={8}
            />
            <small className="muted">At least 8 characters.</small>
          </label>

          <label className="field">
            <span>Workspace name</span>
            <input
              type="text"
              value={workspaceName}
              onChange={(event) => setWorkspaceName(event.target.value)}
              placeholder="Acme Inc."
            />
            <small className="muted">Leave blank to use your name.</small>
          </label>

          {register.isError ? <p className="error-text">{errorMessage(register.error)}</p> : null}

          <button type="submit" className="button primary" disabled={register.isPending}>
            {register.isPending ? 'Creating…' : 'Create workspace'}
          </button>
        </form>

        <p className="muted auth-footer">
          Already have an account? <Link to="/login">Sign in</Link>
        </p>
      </div>
    </div>
  )
}
