import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../../api.js'
import { getLastOrder, saveLastOrder } from '../../auth.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import OrderStatusCard from '../../components/OrderStatusCard.jsx'
import Spinner from '../../components/Spinner.jsx'

export default function MyTicketPage() {
  const { orderId: orderIdFromUrl } = useParams()
  const saved = getLastOrder()

  const [orderId, setOrderId] = useState(orderIdFromUrl || saved?.orderId || '')
  const [phone, setPhone] = useState(
    !orderIdFromUrl || saved?.orderId === orderIdFromUrl ? saved?.phone || '' : ''
  )
  const [order, setOrder] = useState(null)
  const [event, setEvent] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const fetchOrder = useCallback(
    async (id, number, { quiet = false } = {}) => {
      if (!quiet) {
        setBusy(true)
        setError(null)
      }
      try {
        const data = await api.getOrder(id.trim().toUpperCase(), number.trim())
        setOrder(data)
        saveLastOrder({ orderId: data.order_id, phone: number.trim() })
      } catch (err) {
        if (!quiet) {
          setError(err)
          setOrder(null)
        }
      } finally {
        if (!quiet) setBusy(false)
      }
    },
    []
  )

  // Open straight away when we already know both values.
  useEffect(() => {
    if (orderId && phone && !order) fetchOrder(orderId, phone)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    api.getEvent().then(setEvent).catch(() => {})
  }, [])

  // While we are checking the payment, look again every 20 seconds.
  useEffect(() => {
    if (order?.status !== 'pending') return undefined
    const timer = setInterval(() => fetchOrder(order.order_id, phone, { quiet: true }), 20000)
    return () => clearInterval(timer)
  }, [order, phone, fetchOrder])

  function submit(formEvent) {
    formEvent.preventDefault()
    fetchOrder(orderId, phone)
  }

  return (
    <Layout>
      <div className="card">
        <h1>My ticket</h1>
        <p className="muted">
          Enter your order ID and the mobile number you used when booking.
        </p>
        <form onSubmit={submit} noValidate>
          <ErrorBox error={error} />
          <div className="field">
            <label htmlFor="order-id">Order ID</label>
            <input
              id="order-id"
              className="mono"
              placeholder="ORD-XXXXXX"
              value={orderId}
              onChange={(e) => setOrderId(e.target.value.toUpperCase())}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="ticket-phone">Mobile number</label>
            <div className="input-group">
              <span className="input-group__prefix">+91</span>
              <input
                id="ticket-phone"
                inputMode="numeric"
                value={phone}
                onChange={(e) => setPhone(e.target.value.replace(/\D/g, '').slice(0, 10))}
                required
              />
            </div>
          </div>
          <button type="submit" className="btn--block" disabled={busy}>
            {busy && <Spinner />} Show my ticket
          </button>
        </form>
      </div>

      {order && <OrderStatusCard order={order} phone={phone} event={event} />}

      {!order && (
        <p className="center muted">
          <Link to="/">Back to the event page</Link>
        </p>
      )}
    </Layout>
  )
}
