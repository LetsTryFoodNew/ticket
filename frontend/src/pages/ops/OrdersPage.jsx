import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import ConfirmDialog from '../../components/ConfirmDialog.jsx'
import CopyButton from '../../components/CopyButton.jsx'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import StatusBadge from '../../components/StatusBadge.jsx'
import { clockTime, rupees, timeAgo } from '../../format.js'
import { isLocalSite, whatsappLink } from '../../whatsapp.js'

const TABS = [
  { key: 'pending', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'expired', label: 'Expired' },
  { key: 'all', label: 'All' },
]

const REJECT_REASONS = [
  'Payment not found in bank',
  'Amount does not match',
  'Duplicate payment',
  'Other',
]

export default function OrdersPage() {
  const [tab, setTab] = useState('pending')
  const [search, setSearch] = useState('')
  const [rows, setRows] = useState(null)
  const [stats, setStats] = useState(null)
  const [alerts, setAlerts] = useState(null)
  const [retrying, setRetrying] = useState(false)
  const [event, setEvent] = useState(null)
  const [config, setConfig] = useState(null)   // is automatic WhatsApp switched on?
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)

  const [approving, setApproving] = useState(null)   // the order row
  const [approveRef, setApproveRef] = useState('')   // required 12-digit bank reference
  const [approveError, setApproveError] = useState('')
  const [rejecting, setRejecting] = useState(null)
  const [cancelling, setCancelling] = useState(null)
  const [rejectReason, setRejectReason] = useState(REJECT_REASONS[0])
  const [rejectNote, setRejectNote] = useState('')
  const [cancelReason, setCancelReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [resending, setResending] = useState(null)
  const [whatsapping, setWhatsapping] = useState(null)

  // Keep the newest search text for the auto-refresh timer.
  const latest = useRef({ tab, search })
  latest.current = { tab, search }

  const load = useCallback(async ({ quiet = false } = {}) => {
    try {
      const { tab: currentTab, search: currentSearch } = latest.current
      const [orders, numbers, warning] = await Promise.all([
        api.orders({ status: currentTab, q: currentSearch }),
        api.stats(),
        api.alerts(),
      ])
      setRows(orders)
      setStats(numbers)
      setAlerts(warning)
      if (!quiet) setError(null)
    } catch (err) {
      if (!quiet) setError(err)
    }
  }, [])

  useEffect(() => {
    setRows(null)
    load()
  }, [tab, load])

  // Event details are only used to write the WhatsApp message.
  useEffect(() => {
    api.getEvent().then(setEvent).catch(() => {})
    api.opsConfig().then(setConfig).catch(() => {})
  }, [])

  // Search a moment after typing stops.
  useEffect(() => {
    const timer = setTimeout(() => load(), 300)
    return () => clearTimeout(timer)
  }, [search, load])

  // Auto-refresh every 15 seconds (section 11).
  useEffect(() => {
    const timer = setInterval(() => load({ quiet: true }), 15000)
    return () => clearInterval(timer)
  }, [load])

  async function doApprove() {
    if (!/^\d{12}$/.test(approveRef)) {
      setApproveError('Enter the 12-digit reference number shown in your bank app.')
      return
    }
    setBusy(true)
    setError(null)
    setNote(null)
    setApproveError('')
    try {
      const row = await api.approve(approving.order_id, approveRef)
      setNote(
        `Order ${row.order_id} approved. Ticket ${row.ticket_id} emailed to ${row.email}` +
          (autoWhatsapp ? ` and sent on WhatsApp to ${row.phone}.` : '.'),
      )
      setApproving(null)
      setApproveRef('')
      await load()
    } catch (err) {
      setError(err)
      setApproving(null)
      setApproveRef('')
      setApproveError('')
      await load({ quiet: true })
    } finally {
      setBusy(false)
    }
  }

  async function retryConversions() {
    setRetrying(true)
    setError(null)
    setNote(null)
    try {
      const answer = await api.retryConversions()
      setNote(answer.detail)
      await load({ quiet: true })
    } catch (err) {
      setError(err)
    } finally {
      setRetrying(false)
    }
  }

  async function doReject() {
    const reason = rejectReason === 'Other' ? rejectNote.trim() : rejectReason
    if (reason.length < 2) return
    setBusy(true)
    setError(null)
    setNote(null)
    try {
      const row = await api.reject(rejecting.order_id, reason)
      setNote(`Order ${row.order_id} rejected. The buyer was told why.`)
      setRejecting(null)
      setRejectNote('')
      await load()
    } catch (err) {
      setError(err)
      setRejecting(null)
      await load({ quiet: true })
    } finally {
      setBusy(false)
    }
  }

  async function doCancelTicket() {
    if (cancelReason.trim().length < 2) return
    setBusy(true)
    setError(null)
    setNote(null)
    try {
      await api.cancelTicket(cancelling.ticket_id, cancelReason.trim())
      setNote(`Ticket ${cancelling.ticket_id} cancelled. It will not work at the gate.`)
      setCancelling(null)
      setCancelReason('')
      await load()
    } catch (err) {
      setError(err)
      setCancelling(null)
    } finally {
      setBusy(false)
    }
  }

  async function resend(row) {
    setResending(row.order_id)
    setError(null)
    setNote(null)
    try {
      const answer = await api.resendTicket(row.order_id)
      setNote(answer.detail)
    } catch (err) {
      setError(err)
    } finally {
      setResending(null)
    }
  }

  async function sendWhatsapp(row) {
    setWhatsapping(row.order_id)
    setError(null)
    setNote(null)
    try {
      const answer = await api.sendWhatsapp(row.order_id)
      setNote(`${answer.detail} Check the Emails page if it does not arrive.`)
    } catch (err) {
      setError(err)
    } finally {
      setWhatsapping(null)
    }
  }

  const autoWhatsapp = config?.whatsapp_enabled === true
  const pendingCount = stats?.pending_orders ?? 0

  return (
    <Layout wide ops>
      <div className="stats">
        <Stat label="Seats sold" value={stats?.sold_seats} />
        <Stat label="Seats left" value={stats?.seats_left} />
        <Stat label="Pending orders" value={stats?.pending_orders} />
        <Stat label="Revenue" value={stats ? rupees(stats.revenue) : undefined} />
        <Stat label="Checked in" value={stats?.checked_in_seats} />
      </div>

      {stats?.tiers?.length > 1 && (
        <div className="card" style={{ marginBottom: 14, padding: 0, overflowX: 'auto' }}>
          <table className="orders">
            <thead>
              <tr>
                <th>Ticket type</th>
                <th>Price</th>
                <th>Sold</th>
                <th>Holding</th>
                <th>Left</th>
                <th>Revenue</th>
              </tr>
            </thead>
            <tbody>
              {stats.tiers.map((tier) => (
                <tr key={tier.code}>
                  <td>
                    <strong>{tier.name}</strong>
                    {tier.sold_out && <> <span className="badge badge--red">Sold out</span></>}
                  </td>
                  <td>{rupees(tier.price)}</td>
                  <td>
                    <strong>{tier.sold_seats}</strong>
                    <span className="muted"> / {tier.seats}</span>
                  </td>
                  <td>{tier.held_seats}</td>
                  <td>{tier.seats_left}</td>
                  <td className="amount-cell">{rupees(tier.revenue)}</td>
                </tr>
              ))}
              <tr>
                <td><strong>All</strong></td>
                <td />
                <td><strong>{stats.sold_seats}</strong><span className="muted"> / {stats.total_seats}</span></td>
                <td>{stats.held_seats}</td>
                <td>{stats.seats_left}</td>
                <td className="amount-cell"><strong>{rupees(stats.revenue)}</strong></td>
              </tr>
            </tbody>
          </table>
          {stats.discount_given > 0 && (
            <p className="muted small" style={{ margin: '8px 0 0' }}>
              Given away by coupon codes on approved orders:{' '}
              <strong>{rupees(stats.discount_given)}</strong>
            </p>
          )}
          {stats.food_coupons > 0 && (
            <p className="muted small" style={{ padding: '8px 14px', margin: 0 }}>
              Benefit coupons the stalls must honour:{' '}
              <strong>{rupees(stats.coupon_value_owed || stats.food_coupons)}</strong>
              {stats.coupon_value_owed > stats.food_coupons && (
                <> — {rupees(stats.food_coupons)} collected, the rest is the 10% bonus</>
              )}
            </p>
          )}
        </div>
      )}

      <ErrorBox error={error} />

      {alerts && (alerts.failed_conversions.length > 0 || alerts.pending_over_24h.length > 0) && (
        <div className="notice" style={{ marginBottom: 14, borderColor: 'var(--red)' }}>
          {alerts.failed_conversions.length > 0 && (
            <div>
              <strong>{alerts.failed_conversions.length} ad conversion(s) failed.</strong>{' '}
              Check the credentials and alerts logs.
              {alerts.retryable_conversions > 0 && (
                <>
                  {' '}
                  <button
                    type="button"
                    className="btn--ghost btn--small"
                    onClick={retryConversions}
                    disabled={retrying}
                  >
                    {retrying && <Spinner dark />} Retry conversions
                  </button>
                </>
              )}
            </div>
          )}
          {alerts.pending_over_24h.length > 0 && (
            <div style={{ marginTop: alerts.failed_conversions.length ? 8 : 0 }}>
              <strong>{alerts.pending_over_24h.length} payment(s) waiting over 24 hours.</strong>{' '}
              Check the bank app and approve or reject them.
            </div>
          )}
        </div>
      )}

      {note && (
        <div className="notice notice--green" style={{ marginBottom: 14 }}>
          {note}{' '}
          <button type="button" className="btn--link" onClick={() => setNote(null)}>
            Hide
          </button>
        </div>
      )}

      {isLocalSite() && !autoWhatsapp && (
        <p className="muted small" style={{ marginTop: -4, marginBottom: 10 }}>
          Note: WhatsApp messages will contain a <code>localhost</code> link, which does not open
          on a buyer's phone. Start a tunnel (or host the site) before using the WhatsApp button
          for real buyers.
        </p>
      )}

      {config?.whatsapp_mode === 'free_form' && (
        <p className="muted small" style={{ marginTop: -4, marginBottom: 10 }}>
          WhatsApp is on in testing mode: a buyer only receives it if they messaged your WhatsApp
          number in the last 24 hours. Set <code>WHATSAPP_TEMPLATE_NAME</code> in{' '}
          <code>backend/.env</code> to an
          approved template to reach every buyer.
        </p>
      )}

      <div className="row row--between row--wrap" style={{ marginBottom: 10 }}>
        <div className="tabs">
          {TABS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`tab${tab === item.key ? ' tab--active' : ''}`}
              onClick={() => setTab(item.key)}
            >
              {item.label}
              {item.key === 'pending' && pendingCount > 0 ? ` (${pendingCount})` : ''}
            </button>
          ))}
        </div>
        <input
          style={{ maxWidth: 280 }}
          placeholder="Search order ID, name, phone, email or reference"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search orders"
        />
      </div>

      {!rows ? (
        <Loading />
      ) : rows.length === 0 ? (
        <div className="card">Nothing here.</div>
      ) : (
        <div className="table-wrap">
          <table className="orders">
            <thead>
              <tr>
                <th>Time</th>
                <th>Order</th>
                <th>Buyer</th>
                <th>Type</th>
                <th>Qty</th>
                <th>Amount</th>
                <th>Reference</th>
                <th>Status</th>
                <th>What you can do</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.order_id}>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {clockTime(row.utr_submitted_at || row.created_at)}
                    <div className="muted small">
                      {timeAgo(row.utr_submitted_at || row.created_at)}
                    </div>
                  </td>
                  <td className="mono">
                    {row.order_id}
                    {row.ticket_id && (
                      <div className="muted small mono">{row.ticket_id}</div>
                    )}
                  </td>
                  <td>
                    {row.name}
                    <div className="muted small">{row.phone}</div>
                    <div className="muted small">{row.email || 'no email'}</div>
                  </td>
                  <td>
                    {row.tier_name || '—'}
                    {row.offer_name && (
                      <div className="muted small">{row.offer_name}</div>
                    )}
                    {row.food_coupon > 0 && (
                      <div className="muted small">
                        benefit {rupees(row.coupon_value || row.food_coupon)}
                        {row.coupon_value > row.food_coupon && (
                          <> (paid {rupees(row.food_coupon)})</>
                        )}
                      </div>
                    )}
                  </td>
                  <td>{row.quantity}</td>
                  <td className="amount-cell">
                    {rupees(row.amount)}
                    {row.discount > 0 && (
                      <div className="muted small">
                        {row.coupon_code} −{rupees(row.discount)}
                      </div>
                    )}
                  </td>
                  <td>
                    {row.utr ? (
                      <div className="row">
                        <span className="mono">{row.utr}</span>
                        <CopyButton text={row.utr} />
                      </div>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td>
                    <StatusBadge status={row.status} />
                    {row.status === 'approved' && (
                      <div className="small" style={{ marginTop: 4 }}>
                        {row.ticket_status === 'used' ? (
                          <span style={{ color: 'var(--green)' }}>
                            Checked in {clockTime(row.checked_in_at)}
                          </span>
                        ) : row.ticket_status === 'cancelled' ? (
                          <span style={{ color: 'var(--orange)' }}>Ticket cancelled</span>
                        ) : (
                          <span className="muted">Not checked in</span>
                        )}
                      </div>
                    )}
                    {row.status === 'rejected' && row.reject_reason && (
                      <div className="muted small" style={{ marginTop: 4 }}>
                        {row.reject_reason}
                      </div>
                    )}
                  </td>
                  <td>
                    {['pending', 'expired'].includes(row.status) && (
                      <div className="row row--wrap">
                        <button
                          type="button"
                          className="btn--green btn--small"
                          onClick={() => {
                            setApproveRef('')
                            setApproveError('')
                            setApproving(row)
                          }}
                        >
                          Approve
                        </button>
                        {row.status === 'pending' && (
                          <button
                            type="button"
                            className="btn--red btn--small"
                            onClick={() => {
                              setRejectReason(REJECT_REASONS[0])
                              setRejecting(row)
                            }}
                          >
                            Reject
                          </button>
                        )}
                      </div>
                    )}
                    {row.status === 'approved' && (
                      <div className="row row--wrap">
                        <button
                          type="button"
                          className="btn--ghost btn--small"
                          onClick={() => resend(row)}
                          disabled={resending === row.order_id}
                        >
                          {resending === row.order_id && <Spinner dark />} Resend ticket
                        </button>
                        {row.ticket_id && autoWhatsapp && (
                          <button
                            type="button"
                            className="btn--ghost btn--small"
                            onClick={() => sendWhatsapp(row)}
                            disabled={whatsapping === row.order_id}
                            title={`Sends the ticket QR straight to ${row.phone} on WhatsApp.`}
                          >
                            {whatsapping === row.order_id && <Spinner dark />} Send on WhatsApp
                          </button>
                        )}
                        {row.ticket_id && !autoWhatsapp && (
                          <a
                            className="btn-link-plain"
                            href={whatsappLink(row, event)}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={`Opens WhatsApp with a message ready for ${row.phone}. You press send.`}
                          >
                            <button type="button" className="btn--ghost btn--small">
                              Send on WhatsApp
                            </button>
                          </a>
                        )}
                        {row.qr_text && <CopyButton text={row.qr_text} label="Copy QR text" />}
                        {row.ticket_status === 'unused' && (
                          <button
                            type="button"
                            className="btn--ghost btn--small"
                            onClick={() => setCancelling(row)}
                          >
                            Cancel ticket
                          </button>
                        )}
                      </div>
                    )}
                    {!['pending', 'expired', 'approved'].includes(row.status) && (
                      <span className="muted small">Nothing to do</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ---- approve: the operator must check the AMOUNT, not only the UTR ---- */}
      <ConfirmDialog
        open={Boolean(approving)}
        title="Approve this payment?"
        confirmLabel="Yes, approve"
        confirmClass="btn--green"
        busy={busy}
        onCancel={() => {
          setApproving(null)
          setApproveRef('')
          setApproveError('')
        }}
        onConfirm={doApprove}
      >
        {approving && (
          <>
            <p>Did you see this exact payment in your bank app?</p>
            <div className="notice" style={{ marginBottom: 10 }}>
              <div className="big">{rupees(approving.amount)}</div>
              <div style={{ marginTop: 6 }}>
                <strong>{approving.name}</strong>
                <div className="muted small">{approving.phone}</div>
                <div className="muted small">{approving.email || 'no email given'}</div>
              </div>
              <div className="muted small mono" style={{ marginTop: 6 }}>
                note: {approving.order_id}
              </div>
            </div>
            <p className="muted small">
              The buyer does not type a reference number. Match the payment by the{' '}
              <strong>amount</strong> and the <strong>name</strong>, or by the order number in
              the payment note.
            </p>
            <div className="field">
              <label htmlFor="approve-ref">Reference number from your bank app (required)</label>
              <input
                id="approve-ref"
                inputMode="numeric"
                className="mono"
                value={approveRef}
                placeholder="412345678901"
                maxLength={12}
                required
                onChange={(e) => {
                  setApproveRef(e.target.value.replace(/\D/g, '').slice(0, 12))
                  setApproveError('')
                }}
              />
              <div className="field__hint">
                Enter all 12 digits. The same reference cannot approve two orders.
              </div>
              {approveError && (
                <div className="field__hint" role="alert" style={{ color: 'var(--red)' }}>
                  {approveError}
                </div>
              )}
            </div>
            <p className="muted small">
              The ticket will be made and emailed to {approving.email}.
            </p>
          </>
        )}
      </ConfirmDialog>

      {/* ---- reject ---- */}
      <ConfirmDialog
        open={Boolean(rejecting)}
        title="Reject this order?"
        confirmLabel="Yes, reject"
        confirmClass="btn--red"
        busy={busy}
        onCancel={() => setRejecting(null)}
        onConfirm={doReject}
      >
        {rejecting && (
          <>
            <p className="muted small">
              {rejecting.order_id} · {rejecting.name} · {rupees(rejecting.amount)}
            </p>
            <div className="field">
              <label htmlFor="reject-reason">Why?</label>
              <select
                id="reject-reason"
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
              >
                {REJECT_REASONS.map((reason) => (
                  <option key={reason} value={reason}>
                    {reason}
                  </option>
                ))}
              </select>
            </div>
            {rejectReason === 'Other' && (
              <div className="field">
                <label htmlFor="reject-note">Tell the buyer why</label>
                <input
                  id="reject-note"
                  value={rejectNote}
                  onChange={(e) => setRejectNote(e.target.value)}
                  maxLength={200}
                />
              </div>
            )}
            <p className="muted small">The buyer gets an email with this reason.</p>
          </>
        )}
      </ConfirmDialog>

      {/* ---- cancel a ticket ---- */}
      <ConfirmDialog
        open={Boolean(cancelling)}
        title="Cancel this ticket?"
        confirmLabel="Yes, cancel ticket"
        confirmClass="btn--red"
        busy={busy}
        onCancel={() => setCancelling(null)}
        onConfirm={doCancelTicket}
      >
        {cancelling && (
          <>
            <p>
              Ticket <span className="mono">{cancelling.ticket_id}</span> will stop working at the
              gate.
            </p>
            <div className="field">
              <label htmlFor="cancel-reason">Why?</label>
              <input
                id="cancel-reason"
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                placeholder="Refund given"
                maxLength={200}
              />
            </div>
          </>
        )}
      </ConfirmDialog>
    </Layout>
  )
}

function Stat({ label, value }) {
  return (
    <div className="stat">
      <div className="stat__label">{label}</div>
      <div className="stat__value">{value === undefined || value === null ? '—' : value}</div>
    </div>
  )
}
