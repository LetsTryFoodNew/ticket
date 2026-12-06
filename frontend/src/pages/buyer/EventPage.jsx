import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api.js'
import { saveLastOrder } from '../../auth.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import { longDate, posterTime, rupees } from '../../format.js'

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
  // Discount code. `couponText` is what they are typing, `couponCode` is the
  // code the server accepted, and `couponInfo` is the server's own sum. The
  // browser never works out a discount itself.
  const [couponText, setCouponText] = useState('')
  const [couponCode, setCouponCode] = useState('')
  const [couponInfo, setCouponInfo] = useState(null)
  const [couponError, setCouponError] = useState(null)
  const [couponBusy, setCouponBusy] = useState(false)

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

  // The code is worth a different number of rupees on a different ticket, so
  // ask the server again every time the pick or the quantity changes. Only a
  // wrong code counts against the server's guess limit, so this is free.
  useEffect(() => {
    if (!couponCode || !pick) {
      setCouponInfo(null)
      return
    }
    let alive = true
    api
      .checkCoupon({
        code: couponCode,
        ...(pick.kind === 'offer'
          ? { offer: pick.code }
          : { tier: pick.code, quantity: Number(form.quantity) || 1 }),
      })
      .then((info) => {
        if (!alive) return
        setCouponInfo(info)
        setCouponError(null)
      })
      .catch((err) => {
        if (!alive) return
        // The code does not work on this ticket any more - drop it and say why.
        setCouponInfo(null)
        setCouponCode('')
        setCouponError(err)
      })
    return () => {
      alive = false
    }
  }, [couponCode, pick, form.quantity])

  function update(field, value) {
    setForm((old) => ({ ...old, [field]: value }))
  }

  async function applyCoupon() {
    const typed = couponText.trim()
    if (!typed || !pick) return
    setCouponBusy(true)
    setCouponError(null)
    try {
      const info = await api.checkCoupon({
        code: typed,
        ...(pick.kind === 'offer'
          ? { offer: pick.code }
          : { tier: pick.code, quantity: Number(form.quantity) || 1 }),
      })
      setCouponInfo(info)
      setCouponCode(info.code)
      setCouponText(info.code)
    } catch (err) {
      setCouponError(err)
      setCouponInfo(null)
      setCouponCode('')
    }
    setCouponBusy(false)
  }

  function removeCoupon() {
    setCouponCode('')
    setCouponText('')
    setCouponInfo(null)
    setCouponError(null)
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
        // Only the code travels. The server looks the percentage up itself.
        ...(couponCode ? { coupon: couponCode } : {}),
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
  // The crossed-out list price for the same thing, when there is one.
  const listPrice = chosenOffer
    ? chosenOffer.normal_price || 0
    : quantity * (chosenTier?.mrp || 0)
  const coupon = chosenOffer
    ? chosenOffer.food_coupon
    : quantity * (chosenTier?.food_coupon ?? 0)

  // Which ticket type the pick really comes from - an offer's seats come out
  // of its own type, and that type decides whether a code may be used.
  const tierOfPick = chosenOffer
    ? tiers.find((tier) => tier.code === chosenOffer.tier)
    : chosenTier
  const couponsAllowed = tierOfPick ? tierOfPick.coupon_allowed !== false : false
  // Shown only; the server works the real discount out again when ordering.
  const discount = couponInfo && couponInfo.amount === total ? couponInfo.discount : 0
  const payable = total - discount

  return (
    <Layout>
      {/* The poster. One show, so the page opens with it rather than with a form. */}
      <header className="poster">
        {event.presenter && (
          <div className="poster__presenter">Presented by {event.presenter}</div>
        )}
        <h1 className="poster__title">{event.name}</h1>
        {event.subtitle && <div className="poster__subtitle">{event.subtitle}</div>}

        <div className="poster__rule" />

        <dl className="poster__meta">
          <div>
            <dt>Date</dt>
            <dd>{longDate(event.date)}</dd>
          </div>
          <div>
            <dt>Time</dt>
            <dd>
              {posterTime(event.date)}
              {event.time_note ? ` ${event.time_note}` : ''}
            </dd>
          </div>
          <div>
            <dt>Venue</dt>
            <dd>{event.venue}</dd>
          </div>
        </dl>

        <div className="poster__foot">
          <div>
            <div className="poster__price">
              {tiers.length > 1 ? `Tickets from ${rupees(event.price)}` : rupees(event.price)}
            </div>
            <div className="poster__seats">
              {soldOut ? (
                <span className="badge badge--red">Sold out</span>
              ) : few ? (
                <strong className="poster__few">Only {event.seats_left} tickets left!</strong>
              ) : (
                `${event.seats_left} tickets left`
              )}
            </div>
          </div>
          {!soldOut && (
            <a className="poster__cta" href="#book">
              Book now
            </a>
          )}
        </div>
      </header>

      {!soldOut && tiers.length > 1 && (
        <div className="card" id="book">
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
                  <span>
                    {tier.saving > 0 && <s className="muted">{rupees(tier.mrp)}</s>}{' '}
                    <strong className="big">{rupees(tier.price)}</strong>
                  </span>
                </div>
                {tier.blurb && <div className="muted small">{tier.blurb}</div>}
                <div className="row row--wrap small" style={{ marginTop: 6 }}>
                  <span className="muted">
                    {tier.sold_out
                      ? 'Sold out'
                      : tier.seats_left < 20
                        ? `Only ${tier.seats_left} left!`
                        : `${tier.seats_left} left`}
                  </span>
                  {tier.saving > 0 && (
                    <span className="badge badge--green">Save {rupees(tier.saving)}</span>
                  )}
                  {tier.food_coupon > 0 && (
                    <span className="badge badge--grey">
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

      <div className="card" id={tiers.length > 1 ? undefined : 'book'}>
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

            <div className="field">
              <label htmlFor="coupon">Coupon code (if you have one)</label>
              {couponsAllowed ? (
                couponCode ? (
                  <div className="coupon-on">
                    <div>
                      <strong className="mono">{couponCode}</strong>{' '}
                      <span className="badge badge--green">
                        {couponInfo?.percent_off}% off
                      </span>
                      <div className="muted small">
                        {couponInfo?.name} — you save {rupees(discount)}
                        {couponInfo?.capped_from
                          ? ` (${couponInfo.percent_off}% is the most this ticket allows)`
                          : ''}
                      </div>
                    </div>
                    <button type="button" className="btn--ghost btn--small" onClick={removeCoupon}>
                      Remove
                    </button>
                  </div>
                ) : (
                  <div className="input-group">
                    <input
                      id="coupon"
                      value={couponText}
                      placeholder="SAVE10"
                      autoCapitalize="characters"
                      maxLength={24}
                      onChange={(e) =>
                        setCouponText(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ''))
                      }
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault()
                          applyCoupon()
                        }
                      }}
                    />
                    <button
                      type="button"
                      className="btn--ghost"
                      onClick={applyCoupon}
                      disabled={couponBusy || !couponText.trim()}
                    >
                      {couponBusy ? <Spinner /> : 'Apply'}
                    </button>
                  </div>
                )
              ) : (
                <div className="field__hint">
                  Coupon codes do not work on {tierOfPick?.name ?? 'this ticket'}. They can be
                  used on the other ticket types.
                </div>
              )}
              {couponError && (
                <div className="field__hint" style={{ color: 'var(--red)' }}>
                  {couponError.message}
                </div>
              )}
            </div>

            <div className="notice" style={{ marginBottom: 14 }}>
              <div className="row row--between">
                <span>
                  {chosenOffer
                    ? `${chosenOffer.name} (${chosenOffer.seats} seats)`
                    : `${quantity} × ${chosenTier?.name ?? 'Ticket'} at ${rupees(chosenTier?.price ?? event.price)}`}
                  {listPrice > total && (
                    <span className="muted small">
                      {' '}
                      (MRP <s>{rupees(listPrice)}</s>)
                    </span>
                  )}
                </span>
                {discount > 0 ? (
                  <span className="muted">{rupees(total)}</span>
                ) : (
                  <strong className="big">{rupees(total)}</strong>
                )}
              </div>
              {discount > 0 && (
                <>
                  <div className="row row--between" style={{ marginTop: 4, color: 'var(--green)' }}>
                    <span>Coupon {couponCode}</span>
                    <span>− {rupees(discount)}</span>
                  </div>
                  <div
                    className="row row--between"
                    style={{ marginTop: 6, paddingTop: 6, borderTop: '1px solid var(--line)' }}
                  >
                    <span>To pay</span>
                    <strong className="big">{rupees(payable)}</strong>
                  </div>
                </>
              )}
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
