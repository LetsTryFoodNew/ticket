import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import OrderStatusCard from '../../components/OrderStatusCard.jsx'
import Spinner from '../../components/Spinner.jsx'

/**
 * For buyers who have no order ID: the people whose booking came from the
 * old list. Phone number plus the name on the booking.
 */
export default function FindTicketPage() {
  const [phone, setPhone] = useState('')
  const [name, setName] = useState('')
  const [orders, setOrders] = useState(null)
  const [event, setEvent] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.getEvent().then(setEvent).catch(() => {})
  }, [])

  async function submit(formEvent) {
    formEvent.preventDefault()
    setBusy(true)
    setError(null)
    setOrders(null)
    try {
      const answer = await api.findTicket(phone.trim(), name.trim())
      setOrders(answer.orders)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Layout>
      <div className="card">
        <h1>Find my ticket</h1>
        <p className="muted">
          Already paid? Enter the mobile number and the name you booked with, and your ticket
          QR code will appear here. You do not need an order ID.
        </p>
        <form onSubmit={submit} noValidate>
          <ErrorBox error={error} />
          <div className="field">
            <label htmlFor="find-phone">Mobile number you booked with</label>
            <div className="input-group">
              <span className="input-group__prefix">+91</span>
              <input
                id="find-phone"
                inputMode="numeric"
                autoComplete="tel-national"
                value={phone}
                onChange={(e) => setPhone(e.target.value.replace(/\D/g, '').slice(0, 10))}
                required
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="find-name">Name on the booking</label>
            <input
              id="find-name"
              autoComplete="name"
              placeholder="Your first name is enough"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="btn--block" disabled={busy}>
            {busy && <Spinner />} Find my ticket
          </button>
        </form>
      </div>

      {orders?.length > 1 && (
        <p className="center muted small">
          You have {orders.length} bookings on this number. All of them are below.
        </p>
      )}

      {orders?.map((order) => (
        <OrderStatusCard key={order.order_id} order={order} phone={phone} event={event} />
      ))}

      <p className="center muted">
        <Link to="/ticket">I have an order ID</Link> · <Link to="/">Event page</Link>
      </p>
    </Layout>
  )
}
