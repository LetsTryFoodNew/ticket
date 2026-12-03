import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api.js'
import { saveLastOrder } from '../../auth.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import { dateTime, rupees } from '../../format.js'

const EMPTY_FORM = { name: '', email: '', phone: '', quantity: 1 }

export default function EventPage() {
  const navigate = useNavigate()
  const [event, setEvent] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [form, setForm] = useState(EMPTY_FORM)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let alive = true
    api
      .getEvent()
      .then((data) => alive && setEvent(data))
      .catch((err) => alive && setLoadError(err))
    return () => {
      alive = false
    }
  }, [])

  function update(field, value) {
    setForm((old) => ({ ...old, [field]: value }))
  }

  async function submit(submitEvent) {
    submitEvent.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const order = await api.createOrder({
        name: form.name.trim(),
        email: form.email.trim(),
        phone: form.phone.trim(),
        quantity: Number(form.quantity),
      })
      saveLastOrder({ orderId: order.order_id, phone: form.phone.trim() })
      navigate(`/pay/${order.order_id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (loadError) {
    return (
      <Layout>
        <ErrorBox error={loadError} />
      </Layout>
    )
  }
  if (!event) {
    return (
      <Layout>
        <Loading />
      </Layout>
    )
  }

  const soldOut = event.sold_out
  const few = !soldOut && event.seats_left < 20
  const maxForThisOrder = Math.max(1, Math.min(event.max_per_order, event.seats_left))
  const total = Number(form.quantity || 0) * event.price

  return (
    <Layout>
      <div className="card">
        <div className="brand">Live concert</div>
        <h1>{event.name}</h1>
        <table className="detail-list">
          <tbody>
            <tr>
              <td>Date and time</td>
              <td>{dateTime(event.date)}</td>
            </tr>
            <tr>
              <td>Place</td>
              <td>{event.venue}</td>
            </tr>
            <tr>
              <td>Price</td>
              <td>{rupees(event.price)} per ticket</td>
            </tr>
            <tr>
              <td>Seats left</td>
              <td>
                {soldOut ? (
                  <span className="badge badge--red">Sold out</span>
                ) : few ? (
                  <span style={{ color: 'var(--red)' }}>Only {event.seats_left} left!</span>
                ) : (
                  event.seats_left
                )}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>Book your tickets</h2>
        {soldOut ? (
          <div className="notice">
            <strong>Sold out.</strong>
            <p style={{ margin: '6px 0 0' }}>All tickets are gone. Please check back later.</p>
          </div>
        ) : (
          <form onSubmit={submit} noValidate>
            <ErrorBox error={error} />

            <div className="field">
              <label htmlFor="name">Your name</label>
              <input
                id="name"
                value={form.name}
                onChange={(e) => update('name', e.target.value)}
                autoComplete="name"
                required
                maxLength={60}
              />
            </div>

            <div className="field">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                type="email"
                value={form.email}
                onChange={(e) => update('email', e.target.value)}
                autoComplete="email"
                required
              />
              <div className="field__hint">Your ticket will be sent to this email.</div>
            </div>

            <div className="field">
              <label htmlFor="phone">Mobile number</label>
              <div className="input-group">
                <span className="input-group__prefix">+91</span>
                <input
                  id="phone"
                  inputMode="numeric"
                  value={form.phone}
                  onChange={(e) => update('phone', e.target.value.replace(/\D/g, '').slice(0, 10))}
                  autoComplete="tel-national"
                  required
                />
              </div>
              <div className="field__hint">You will need this number to open your ticket.</div>
            </div>

            <div className="field">
              <label htmlFor="quantity">How many tickets?</label>
              <select
                id="quantity"
                value={form.quantity}
                onChange={(e) => update('quantity', e.target.value)}
              >
                {Array.from({ length: maxForThisOrder }, (_, index) => index + 1).map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </div>

            <div className="notice" style={{ marginBottom: 14 }}>
              <div className="row row--between">
                <span>
                  {form.quantity} × {rupees(event.price)}
                </span>
                <strong className="big">{rupees(total)}</strong>
              </div>
            </div>

            <button type="submit" className="btn--block" disabled={busy}>
              {busy && <Spinner />} Pay with UPI
            </button>
            <p className="muted center" style={{ marginTop: 10 }}>
              You will pay by scanning a UPI QR code on the next page.
            </p>
          </form>
        )}
      </div>

      <p className="center muted">
        Already bought a ticket? <Link to="/find">Find my ticket</Link>
      </p>
    </Layout>
  )
}
