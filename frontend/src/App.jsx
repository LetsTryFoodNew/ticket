import { Suspense, lazy, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { getStaff } from './auth.js'
import { trackPageView } from './tracking.js'
import { Loading } from './components/Spinner.jsx'
import EventPage from './pages/buyer/EventPage.jsx'
import FindTicketPage from './pages/buyer/FindTicketPage.jsx'
import MyTicketPage from './pages/buyer/MyTicketPage.jsx'
import PayPage from './pages/buyer/PayPage.jsx'
import CouponsPage from './pages/ops/CouponsPage.jsx'
import EmailsPage from './pages/ops/EmailsPage.jsx'
import LoginPage, { homeFor } from './pages/ops/LoginPage.jsx'
import OrdersPage from './pages/ops/OrdersPage.jsx'
import ScanLogPage from './pages/ops/ScanLogPage.jsx'

// The camera library is big and only the gate needs it, so it is loaded
// only when the scanner page is opened.
const ScannerPage = lazy(() => import('./pages/ops/ScannerPage.jsx'))

/**
 * Keeps staff pages closed:
 *   no token            -> login page
 *   gate role on /ops/* -> only the scanner
 */
function RequireStaff({ role, children }) {
  const staff = getStaff()
  if (!staff) return <Navigate to="/ops/login" replace />
  if (role === 'admin' && staff.role !== 'admin') return <Navigate to={homeFor(staff.role)} replace />
  return children
}

export default function App() {
  const location = useLocation()

  // Client-side route changes do not reload the page, so send a Meta PageView
  // for each new route once consent is granted.
  useEffect(() => {
    trackPageView()
  }, [location.pathname, location.search])

  return (
    <Suspense fallback={<Loading />}>
    <Routes>
      {/* buyer */}
      <Route path="/" element={<EventPage />} />
      <Route path="/pay/:orderId" element={<PayPage />} />
      <Route path="/find" element={<FindTicketPage />} />
      <Route path="/ticket" element={<MyTicketPage />} />
      <Route path="/ticket/:orderId" element={<MyTicketPage />} />

      {/* operations */}
      <Route path="/ops/login" element={<LoginPage />} />
      <Route
        path="/ops/orders"
        element={
          <RequireStaff role="admin">
            <OrdersPage />
          </RequireStaff>
        }
      />
      <Route
        path="/ops/scan"
        element={
          <RequireStaff>
            <ScannerPage />
          </RequireStaff>
        }
      />
      <Route
        path="/ops/coupons"
        element={
          <RequireStaff role="admin">
            <CouponsPage />
          </RequireStaff>
        }
      />
      <Route
        path="/ops/emails"
        element={
          <RequireStaff role="admin">
            <EmailsPage />
          </RequireStaff>
        }
      />
      <Route
        path="/ops/scans"
        element={
          <RequireStaff role="admin">
            <ScanLogPage />
          </RequireStaff>
        }
      />
      <Route path="/ops" element={<Navigate to="/ops/login" replace />} />

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
  )
}
