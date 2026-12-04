import { NavLink, useNavigate } from 'react-router-dom'
import { getStaff, logout } from '../auth.js'

/** Page frame. Buyer pages are narrow; operations pages are wide. */
export default function Layout({ children, wide = false, ops = false }) {
  return (
    <>
      {ops && <OpsTopBar />}
      <div className={`page ${wide ? 'page--wide' : 'page--narrow'}`}>{children}</div>
    </>
  )
}

function OpsTopBar() {
  const staff = getStaff()
  const navigate = useNavigate()
  const isAdmin = staff?.role === 'admin'

  function signOut() {
    logout()
    navigate('/ops/login', { replace: true })
  }

  return (
    <nav className="topbar">
      {isAdmin && <NavLink to="/ops/orders">Orders</NavLink>}
      <NavLink to="/ops/scan">Scanner</NavLink>
      {isAdmin && <NavLink to="/ops/coupons">Coupons</NavLink>}
      {isAdmin && <NavLink to="/ops/emails">Emails</NavLink>}
      {isAdmin && <NavLink to="/ops/scans">Scan log</NavLink>}
      <span className="topbar__spacer" />
      <span className="topbar__who">
        {staff?.username} ({staff?.role})
      </span>
      <button type="button" className="btn--ghost btn--small" onClick={signOut}>
        Logout
      </button>
    </nav>
  )
}
