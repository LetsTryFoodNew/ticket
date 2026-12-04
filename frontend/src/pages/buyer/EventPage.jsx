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
  // What the buyer picked: a ticket type, or an offer. The code is all the
  // server needs - it works out every rupee itself.
  const [pick, setPick] = useState(null)   // { kind: 'tier' | 'offer', code }

  useEffect(() => {
    let alive = true
    api
      .getEvent()
      .then((data) => {
        if (!alive) return
        setEvent(data)
        const first = (data.tiers || []).find((tier) => !tier.sold_out)
        if (first) setPick({ kind: 'tier', code: first.code })
      })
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
        ...(pick?.kind === 'offer'
          ? { offer: pick.code }
          : { tier: pick?.code, quantity: Number(form.quantity) }),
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
  const tiers = event.tiers || []
  const offers = event.offers || []

  const chosenTier = pick?.kind === 'tier' ? tiers.find((t) => t.code === pick.code) : null
  const chosenOffer = pick?.kind === 'offer' ? offers.find((o) => o.code === pick.code) : null

  const maxForThisOrder = Math.max(
    1,
    Math.min(event.max_per_order, chosenTier ? chosenTier.seats_left : event.seats_left),
  )
  const quantity = Math.min(Number(form.quantity || 1), maxForThisOrder)
  const total = chosenOffer ? chosenOffer.price : quantity * (chosenTier?.price ?? event.price)
  const coupon = chosenOffer
    ? chosenOffer.food_coupon
    : quantity * (chosenTier?.food_coupon ?? 0)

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
              <td>
                {tiers.length > 1 ? `From ${rupees(event.price)}` : `${rupees(event.price)} per ticket`}
              </td>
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

      {!soldOut && tiers.length > 1 && (
        <div className="card">
          <h2>Choose your ticket</h2>
          <div className="picker">
            {tiers.map((tier) => (
              <button
                type="button"
                key={tier.code}
                className={`pick${pick?.kind === 'tier' && pick.code === tier.code ? ' pick--on' : ''}${tier.sold_out ? ' pick--off' : ''}`}
                disabled={tier.sold_out}
                aria-pressed={pick?.kind === 'tier' && pick.code === tier.code}
                onClick={() => setPick({ kind: 'tier', code: tier.code })}
              >
                <div className="row row--between">
                  <strong>{tier.name}</strong>
                  <strong className="big">{rupees(tier.price)}</strong>
                </div>
                {tier.blurb && <div className="muted small">{tier.blurb}</div>}
                <div className="row row--between small" style={{ marginTop: 6 }}>
                  <span className="muted">
                    {tier.sold_out
                      ? 'Sold out'
                      : tier.seats_left < 20
                        ? `Only ${tier.seats_left} left!`
                        : `${tier.seats_left} left`}
                  </span>
                  {tier.food_coupon > 0 && (
                    <span className="badge badge--green">
                      {rupees(tier.food_coupon)} food coupon
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>

          {offers.length > 0 && (
            <>
              <h2 style={{ marginTop: 22 }}>Offers</h2>
              <div className="picker">
                {offers.map((offer) => (
                  <button
                    type="button"
                    key={offer.code}
                    className={`pick${pick?.kind === 'offer' && pick.code === offer.code ? ' pick--on' : ''}${offer.available ? '' : ' pick--off'}`}
                    disabled={!offer.available}
                    aria-pressed={pick?.kind === 'offer' && pick.code === offer.code}
                    onClick={() => setPick({ kind: 'offer', code: offer.code })}
                  >
                    <div className="row row--between">
                      <strong>{offer.name}</strong>
                      <span>
                        <s className="muted">{rupees(offer.normal_price)}</s>{' '}
                        <strong className="big">{rupees(offer.price)}</strong>
                      </span>
                    </div>
                    <div className="muted small">
                      {offer.seats} × {offer.tier_name}
                      {offer.blurb ? ` — ${offer.blurb}` : ''}
                    </div>
                    <div className="row row--between small" style={{ marginTop: 6 }}>
                      <span className="badge badge--green">Save {rupees(offer.saving)}</span>
                      {offer.available ? (
                        offer.food_coupon > 0 && (
                          <span className="muted">{rupees(offer.food_coupon)} food coupon</span>
                        )
                      ) : (
                        <span className="muted">Not available</span>
                      )}
                    </div>
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      )}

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

            {chosenOffer ? (
              <div className="notice" style={{ marginBottom: 14 }}>
                <strong>{chosenOffer.name}</strong> — {chosenOffer.seats} ×{' '}
                {chosenOffer.tier_name}. The number of tickets is fixed for this offer.
              </div>
            ) : (
              <div className="field">
                <label htmlFor="quantity">How many tickets?</label>
                <select
                  id="quantity"
                  value={quantity}
                  onChange={(e) => update('quantity', e.target.value)}
                >
                  {Array.from({ length: maxForThisOrder }, (_, index) => index + 1).map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="notice" style={{ marginBottom: 14 }}>
              <div className="row row--between">
                <span>
                  {chosenOffer
                    ? `${chosenOffer.name} (${chosenOffer.seats} seats)`
                    : `${quantity} × ${chosenTier?.name ?? 'Ticket'} at ${rupees(chosenTier?.price ?? event.price)}`}
                </span>
                <strong className="big">{rupees(total)}</strong>
              </div>
              {coupon > 0 && (
                <div className="muted small" style={{ marginTop: 6 }}>
                  Includes {rupees(coupon)} to spend at the food stalls.
                </div>
              )}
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
