import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api.js'
import { getLastOrder, saveLastOrder } from '../../auth.js'
import CopyButton from '../../components/CopyButton.jsx'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import OrderStatusCard from '../../components/OrderStatusCard.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import { countdown, isMobile, rupees } from '../../format.js'

export default function PayPage() {
  const { orderId } = useParams()
  const navigate = useNavigate()
  const saved = getLastOrder()
  const phone = saved?.orderId === orderId ? saved.phone : ''

  const [order, setOrder] = useState(null)
  const [event, setEvent] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [utr, setUtr] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [justSent, setJustSent] = useState(false)
  const [left, setLeft] = useState(null)

  const load = useCallback(async () => {
    const data = await api.getOrder(orderId, phone)
    setOrder(data)
    return data
  }, [orderId, phone])

  useEffect(() => {
    if (!phone) return
    load().catch(setLoadError)
    api.getEvent().then(setEvent).catch(() => {})
  }, [load, phone])

  // Countdown "Pay within 29:41"
  useEffect(() => {
    if (!order || order.status !== 'awaiting_payment') return undefined
    function tick() {
      const { left: seconds, text } = countdown(order.expires_at)
      setLeft({ seconds, text })
      if (seconds === 0) load().catch(() => {})
    }
    tick()
    const timer = setInterval(tick, 1000)
    return () => clearInterval(timer)
  }, [order, load])

  if (!phone) {
    // Someone opened the link on another phone or cleared their browser.
    return (
      <Layout>
        <div className="card">
          <h1>Open your order</h1>
          <p className="muted">
            Please enter the mobile number you used, so we can show your order.
          </p>
          <Link to={`/ticket/${orderId}`}>
            <button type="button" className="btn--block">Continue</button>
          </Link>
        </div>
      </Layout>
    )
  }

  if (loadError) {
    return (
      <Layout>
        <ErrorBox error={loadError} />
        <Link to="/">
          <button type="button" className="btn--block">Start again</button>
        </Link>
      </Layout>
    )
  }

  if (!order) {
    return (
      <Layout>
        <Loading />
      </Layout>
    )
  }

  // Already paid / decided: show the same card as the "My ticket" page.
  if (order.status !== 'awaiting_payment') {
    return (
      <Layout>
        {justSent && order.status === 'pending' && (
          <div className="card">
            <h1>Order received!</h1>
            <p>
              We are checking your payment. Your ticket will come to <strong>{order.email}</strong>.
            </p>
            <Link to={`/ticket/${order.order_id}`}>
              <button type="button" className="btn--block">Go to my ticket</button>
            </Link>
          </div>
        )}
        <OrderStatusCard order={order} phone={phone} event={event} />
      </Layout>
    )
  }

  async function sendUtr(formEvent) {
    formEvent.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const updated = await api.submitUtr(orderId, phone, utr)
      saveLastOrder({ orderId, phone })
      setOrder(updated)
      setJustSent(true)
    } catch (err) {
      setError(err)
      if (err.status === 410) load().catch(() => {})
    } finally {
      setBusy(false)
    }
  }

  const expired = left && left.seconds === 0

  return (
    <Layout>
      <div className="card">
        <div className="brand">Step 1 of 2</div>
        <div className="step-title">
          <span className="step-number">1</span>
          <h1 style={{ margin: 0 }}>Pay {rupees(order.amount)}</h1>
        </div>

        <p className="muted">
          Scan this QR with Google Pay, PhonePe, Paytm or any UPI app.
        </p>

        <div className="qr-box">
          <img src={order.payment.upi_qr} alt="UPI payment QR code" />
        </div>

        <div className="upi-id">
          <span className="mono">{order.payment.upi_id}</span>
          <CopyButton text={order.payment.upi_id} label="Copy UPI ID" />
        </div>

        {isMobile() && (
          <a href={order.payment.upi_link}>
            <button type="button" className="btn--block" style={{ marginTop: 12 }}>
              Open UPI app
            </button>
          </a>
        )}

        <div className="notice notice--warn" style={{ marginTop: 14 }}>
          Pay the exact amount <strong>{rupees(order.amount)}</strong>. A wrong amount means the
          order will be rejected.
        </div>

        <p className="center" style={{ marginTop: 14, marginBottom: 0 }}>
          {expired ? (
            <span style={{ color: 'var(--red)' }}>Time is over.</span>
          ) : (
            <>
              Pay within <span className="countdown">{left ? left.text : '…'}</span>
            </>
          )}
        </p>
      </div>

      <div className="card">
        <div className="step-title">
          <span className="step-number">2</span>
          <h2 style={{ margin: 0 }}>Enter your UTR number</h2>
        </div>
        <p className="muted">
          After paying, your UPI app shows a 12-digit number. Type it here so we can find your
          payment.
        </p>

        <form onSubmit={sendUtr} noValidate>
          <ErrorBox error={error} />
          <div className="field">
            <label htmlFor="utr">UTR number (12 digits)</label>
            <input
              id="utr"
              inputMode="numeric"
              className="mono"
              value={utr}
              placeholder="412345678901"
              onChange={(e) => setUtr(e.target.value.replace(/\D/g, '').slice(0, 12))}
              maxLength={12}
              required
            />
            <div className="field__hint">{utr.length}/12 numbers</div>
          </div>

          <button type="submit" className="btn--block" disabled={busy || utr.length !== 12}>
            {busy && <Spinner />} I have paid
          </button>
        </form>

        <details className="help">
          <summary>Where do I find the UTR?</summary>
          <ul>
            <li>
              <strong>Google Pay:</strong> open the payment → “UPI transaction ID”.
            </li>
            <li>
              <strong>PhonePe:</strong> History → open the payment → “UTR”.
            </li>
            <li>
              <strong>Paytm:</strong> payment details → “UPI Ref No.”.
            </li>
          </ul>
          <p className="muted small" style={{ marginTop: 8 }}>
            The name changes between app versions, but it is always a 12-digit number.
          </p>
        </details>
      </div>

      {expired && (
        <div className="card">
          <h2>This order has expired</h2>
          <p className="muted">The seats were given back. Please book again.</p>
          <button type="button" className="btn--block" onClick={() => navigate('/')}>
            Start again
          </button>
        </div>
      )}
    </Layout>
  )
}
