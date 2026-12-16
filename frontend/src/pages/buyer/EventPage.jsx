import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api.js'
import { saveLastOrder } from '../../auth.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import { longDate, posterTime, rupees } from '../../format.js'
import { attributionForOrder, pushLead, setConsent, trackViewContent } from '../../tracking.js'

const EMPTY_FORM = { name: '', email: '', phone: '', quantity: 1 }
const PRIVACY_URL = 'https://arambh-group.com/#privacy'

// The benefit coupon add-on. One component for the pricing cards and the
// booking panel, so both read and write the same `foodCoupon` state and never
// drift. `amount` is what it costs, `value` is what the stalls honour - they
// differ by the bonus percentage set in tiers.json.
function AddonToggle({ amount, value, on, onToggle, hint }) {
  return (
    <button
      type="button"
      className={`addon${on ? ' addon--on' : ''}`}
      aria-pressed={on}
      onClick={onToggle}
    >
      <span className="addon__mark" aria-hidden="true">
        {on ? '✓' : '+'}
      </span>
      <span className="addon__text">
        <span className="addon__title">
          {on ? 'Benefit coupon added' : 'Add benefit coupon'}
          <span className="addon__delta">+{rupees(amount)}</span>
        </span>
        {hint && <span className="addon__hint">{hint}</span>}
      </span>
    </button>
  )
}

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
  // The food coupon is an add-on, not part of the ticket price. Off until the
  // buyer turns it on, and reset whenever they pick a different ticket.
  const [foodCoupon, setFoodCoupon] = useState(false)
  // Ad-measurement consent is always off by default. Nothing is captured or
  // sent unless the buyer ticks this box.
  const [consent, setConsentState] = useState(false)
  // The detailed price breakdown starts collapsed; tapping To pay opens it.
  const [breakdownOpen, setBreakdownOpen] = useState(false)
  const viewTracked = useRef(false)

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

  // ViewContent fires once the event is loaded and consent has been granted.
  useEffect(() => {
    if (!event || !consent || viewTracked.current) return
    viewTracked.current = true
    trackViewContent({
      content_name: event.name,
      content_category: 'Concert',
      content_type: 'product',
      content_ids: (event.tiers || []).map((tier) => tier.code),
      value: event.price,
      currency: 'INR',
    })
  }, [event, consent])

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
        food_coupon: foodCoupon,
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
  }, [couponCode, pick, form.quantity, foodCoupon])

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
        food_coupon: foodCoupon,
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

  // Clicking the add-on on a card also picks that card, so the price the
  // buyer sees is the one they just added to.
  function toggleAddon(kind, code) {
    if (pick?.kind === kind && pick.code === code) {
      setFoodCoupon((on) => !on)
    } else {
      setPick({ kind, code })
      setFoodCoupon(true)
    }
  }

  function toggleConsent(checked) {
    setConsentState(checked)
    setConsent(checked)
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
        // The add-on is a yes/no. The server knows what it costs.
        food_coupon: foodCoupon,
        // Ad identifiers travel only with explicit buyer consent.
        consent,
        ...(consent ? attributionForOrder(true) : {}),
      })
      if (consent) {
        pushLead(order, {
          content_name:
            (chosenOffer && chosenOffer.name) ||
            (chosenTier && chosenTier.name) ||
            event.name,
          content_ids: [
            (chosenOffer && chosenOffer.code) ||
              (chosenTier && chosenTier.code) ||
              'TICKET',
          ],
        })
      }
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
  const tiers = event.tiers || []
  const offers = event.offers || []

  const chosenTier = pick?.kind === 'tier' ? tiers.find((t) => t.code === pick.code) : null
  const chosenOffer = pick?.kind === 'offer' ? offers.find((o) => o.code === pick.code) : null

  const maxForThisOrder = Math.max(
    1,
    Math.min(event.max_per_order, chosenTier ? chosenTier.seats_left : event.seats_left),
  )
  const quantity = Math.min(Number(form.quantity || 1), maxForThisOrder)

  // The benefit coupon is an add-on, never part of the ticket price. It is
  // off until the buyer turns it on, and both numbers come from the server:
  // `addonEach` is what it costs, `addonValueEach` what the stalls honour.
  const addonEach = chosenOffer ? chosenOffer.food_coupon : (chosenTier?.food_coupon ?? 0)
  const addonValueEach = chosenOffer
    ? (chosenOffer.coupon_value ?? 0)
    : (chosenTier?.coupon_value ?? 0)
  const addonOffered = addonEach > 0
  const addon = foodCoupon && addonOffered ? (chosenOffer ? addonEach : quantity * addonEach) : 0
  const addonValue =
    foodCoupon && addonOffered ? (chosenOffer ? addonValueEach : quantity * addonValueEach) : 0

  const ticketTotal = chosenOffer
    ? chosenOffer.price
    : quantity * (chosenTier?.price ?? event.price)
  const total = ticketTotal + addon
  // The crossed-out list price for the same thing, when there is one.
  const listPrice = chosenOffer
    ? chosenOffer.normal_price || 0
    : quantity * (chosenTier?.mrp || 0)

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
            {soldOut && (
              <div className="poster__seats">
                <span className="badge badge--red">Sold out</span>
              </div>
            )}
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
            {tiers.map((tier) => {
              const on = pick?.kind === 'tier' && pick.code === tier.code
              const addonOn = on && foodCoupon
              return (
                <div key={tier.code} className="pick-wrap">
                  <button
                    type="button"
                    className={`pick${on ? ' pick--on' : ''}${tier.sold_out ? ' pick--off' : ''}`}
                    disabled={tier.sold_out}
                    aria-pressed={on}
                    onClick={() => {
                      if (on) return
                      setPick({ kind: 'tier', code: tier.code })
                      setFoodCoupon(false)
                    }}
                  >
                    <div className="row row--between">
                      <strong>{tier.name}</strong>
                      <span>
                        {tier.saving > 0 && <s className="muted">{rupees(tier.mrp)}</s>}{' '}
                        <strong className="big">
                          {rupees(tier.price + (addonOn ? tier.food_coupon : 0))}
                        </strong>
                      </span>
                    </div>
                    {tier.blurb && <div className="muted small">{tier.blurb}</div>}
                    <div className="row row--wrap small" style={{ marginTop: 6 }}>
                      {tier.sold_out && <span className="badge badge--red">Sold out</span>}
                      {addonOn ? (
                        <span className="muted">
                          {rupees(tier.price)} ticket + {rupees(tier.food_coupon)} coupon
                        </span>
                      ) : (
                        tier.saving > 0 && (
                          <span className="badge badge--green">Save {rupees(tier.saving)}</span>
                        )
                      )}
                    </div>
                  </button>
                  {tier.food_coupon > 0 && !tier.sold_out && (
                    <AddonToggle
                      amount={tier.food_coupon}
                      value={tier.coupon_value}
                      on={on && foodCoupon}
                      onToggle={() => toggleAddon('tier', tier.code)}
                      hint={`${rupees(tier.food_coupon)} per ticket buys ${rupees(tier.coupon_value)} at the food stalls`}
                    />
                  )}
                </div>
              )
            })}
          </div>

          {offers.length > 0 && (
            <>
              <h2 style={{ marginTop: 22 }}>Offers</h2>
              <div className="picker">
                {offers.map((offer) => {
                  const on = pick?.kind === 'offer' && pick.code === offer.code
                  const addonOn = on && foodCoupon
                  return (
                    <div key={offer.code} className="pick-wrap">
                      <button
                        type="button"
                        className={`pick${on ? ' pick--on' : ''}${offer.available ? '' : ' pick--off'}`}
                        disabled={!offer.available}
                        aria-pressed={on}
                        onClick={() => {
                          if (on) return
                          setPick({ kind: 'offer', code: offer.code })
                          setFoodCoupon(false)
                        }}
                      >
                        <div className="row row--between">
                          <strong>{offer.name}</strong>
                          <span>
                            <s className="muted">{rupees(offer.normal_price)}</s>{' '}
                            <strong className="big">
                              {rupees(offer.price + (addonOn ? offer.food_coupon : 0))}
                            </strong>
                          </span>
                        </div>
                        <div className="muted small">
                          {offer.seats} × {offer.tier_name}
                          {offer.blurb ? ` — ${offer.blurb}` : ''}
                        </div>
                        <div className="row row--between small" style={{ marginTop: 6 }}>
                          {addonOn ? (
                            <span className="muted">
                              {rupees(offer.price)} bundle + {rupees(offer.food_coupon)} coupon
                            </span>
                          ) : (
                            <span className="badge badge--green">
                              Save {rupees(offer.saving)}
                            </span>
                          )}
                          {!offer.available && <span className="muted">Not available</span>}
                        </div>
                      </button>
                      {offer.food_coupon > 0 && offer.available && (
                        <AddonToggle
                          amount={offer.food_coupon}
                          value={offer.coupon_value}
                          on={on && foodCoupon}
                          onToggle={() => toggleAddon('offer', offer.code)}
                          hint={`${rupees(offer.food_coupon)} for this bundle buys ${rupees(offer.coupon_value)} at the stalls`}
                        />
                      )}
                    </div>
                  )
                })}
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
                placeholder="you@example.com"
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

            {addonOffered && (
              <div className="field">
                <label>Benefit coupon (optional)</label>
                <AddonToggle
                  amount={addonEach}
                  value={addonValueEach}
                  on={foodCoupon}
                  onToggle={() => setFoodCoupon((on) => !on)}
                  hint={
                    chosenOffer
                      ? `${rupees(addonEach)} for this bundle buys ${rupees(addonValueEach)} at the stalls`
                      : `${rupees(addonEach)} per ticket buys ${rupees(addonValueEach)} at the stalls`
                  }
                />
                <div className="field__hint">
                  {foodCoupon
                    ? `You will have ${rupees(addonValue)} to spend at the food stalls. Tap again to remove it.`
                    : 'Not included by default. Add it and you get 10% more than you pay.'}
                </div>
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
              <button
                type="button"
                className="row row--between breakdown-toggle"
                aria-expanded={breakdownOpen}
                aria-controls="price-breakdown"
                onClick={() => setBreakdownOpen((open) => !open)}
              >
                <span>To pay</span>
                <span className="breakdown-toggle__right">
                  <strong className="big">{rupees(payable)}</strong>
                  <span
                    className={`breakdown-chevron${breakdownOpen ? ' breakdown-chevron--open' : ''}`}
                    aria-hidden="true"
                  >
                    ▾
                  </span>
                </span>
              </button>
              <div
                id="price-breakdown"
                className={`breakdown${breakdownOpen ? ' breakdown--open' : ''}`}
              >
                <div className="breakdown__inner">
                  <div className="breakdown__rows">
                    <div className="row row--between">
                      <span>
                        {chosenOffer
                          ? `${chosenOffer.name} (${chosenOffer.seats} seats)`
                          : `${quantity} × ${chosenTier?.name ?? 'Ticket'} at ${rupees(chosenTier?.price ?? event.price)}`}
                        {listPrice > ticketTotal && (
                          <span className="muted small">
                            {' '}
                            (MRP <s>{rupees(listPrice)}</s>)
                          </span>
                        )}
                      </span>
                      <strong>{rupees(ticketTotal)}</strong>
                    </div>
                    {addon > 0 && (
                      <div className="row row--between" style={{ marginTop: 4 }}>
                        <span>
                          Benefit coupon
                          {addonValue > addon && (
                            <span className="muted small"> (worth {rupees(addonValue)})</span>
                          )}
                        </span>
                        <span>{rupees(addon)}</span>
                      </div>
                    )}
                    {discount > 0 && (
                      <div
                        className="row row--between"
                        style={{ marginTop: 4, color: 'var(--green)' }}
                      >
                        <span>Coupon {couponCode}</span>
                        <span>− {rupees(discount)}</span>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>

            <div className="field">
              <label className="consent-check">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => toggleConsent(e.target.checked)}
                />
                <span>
                  I agree to cookies and ad measurement for this booking.{' '}
                  <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer">
                    Privacy policy
                  </a>
                </span>
              </label>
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
