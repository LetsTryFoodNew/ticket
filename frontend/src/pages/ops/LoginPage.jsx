import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api.js'
import { getStaff, saveStaff } from '../../auth.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner from '../../components/Spinner.jsx'

/** Where each role lands after logging in. */
export function homeFor(role) {
  return role === 'admin' ? '/ops/orders' : '/ops/scan'
}

export default function LoginPage() {
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const alreadyIn = getStaff()

  async function submit(formEvent) {
    formEvent.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const staff = await api.login(username.trim(), password)
      saveStaff(staff)
      navigate(homeFor(staff.role), { replace: true })
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Layout>
      <div className="card" style={{ marginTop: 24 }}>
        <div className="brand">Staff only</div>
        <h1>Log in</h1>

        {alreadyIn && (
          <div className="notice" style={{ marginBottom: 14 }}>
            You are logged in as <strong>{alreadyIn.username}</strong> ({alreadyIn.role}).{' '}
            <button
              type="button"
              className="btn--link"
              onClick={() => navigate(homeFor(alreadyIn.role))}
            >
              Continue
            </button>
          </div>
        )}

        <form onSubmit={submit} noValidate>
          <ErrorBox error={error} />
          <div className="field">
            <label htmlFor="username">Username</label>
            <input
              id="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>
          <button type="submit" className="btn--block" disabled={busy}>
            {busy && <Spinner />} Log in
          </button>
        </form>
      </div>
    </Layout>
  )
}
