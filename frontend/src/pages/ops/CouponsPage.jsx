import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api.js'
import ConfirmDialog from '../../components/ConfirmDialog.jsx'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import { dateTime, rupees } from '../../format.js'

const EMPTY = { name: '', code: '', percent_off: 10 }

export default function CouponsPage() {
  const [rows, setRows] = useState(null)
  const [tiers, setTiers] = useState([])
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState(null)      // whole-page errors
  const [formError, setFormError] = useState(null)
  const [note, setNote] = useState(null)
  const [busy, setBusy] = useState(false)
  const [working, setWorking] = useState(null)  // the code being changed
  const [deleting, setDeleting] = useState(null)

  const load = useCallback(() => {
    api.coupons().then(setRows).catch(setError)
  }, [])

  useEffect(() => {
    load()
    api
      .getEvent()
      .then((event) => setTiers(event.tiers || []))
      .catch(() => setTiers([]))
  }, [load])

  async function create(submitEvent) {
    submitEvent.preventDefault()
    setFormError(null)
    setNote(null)
    setBusy(true)
    try {
      const made = await api.createCoupon({
        name: form.name.trim(),
        code: form.code.trim(),
        percent_off: Number(form.percent_off),
      })
      setForm(EMPTY)
      setNote(`Coupon ${made.code} is ready to use: ${made.percent_off}% off.`)
      load()
    } catch (err) {
      setFormError(err)
    }
    setBusy(false)
  }

  async function toggle(row) {
    setWorking(row.code)
    setError(null)
    setNote(null)
    try {
      const changed = await api.setCouponActive(row.code, !row.active)
      setNote(`${changed.code} is now ${changed.active ? 'on' : 'off'}.`)
      load()
    } catch (err) {
      setError(err)
    }
    setWorking(null)
  }

  async function remove() {
    const row = deleting
    setWorking(row.code)
    setError(null)
    setNote(null)
    try {
      const answer = await api.deleteCoupon(row.code)
      setNote(answer.detail)
      load()
    } catch (err) {
      setError(err)
    }
    setWorking(null)
    setDeleting(null)
  }

  const allowed = tiers.filter((tier) => tier.coupon_allowed !== false)
  const barred = tiers.filter((tier) => tier.coupon_allowed === false)

  return (
    <Layout wide ops>
      <h1>Coupon codes</h1>
      <p className="muted">
        A coupon takes a percentage off one order. The buyer types the code on the booking page.
      </p>

      {tiers.length > 1 && (
        <div className="notice" style={{ marginBottom: 16 }}>
          <div>
            Each ticket type has its own ceiling. A code worth more than the ceiling is{' '}
            <strong>trimmed</strong> to it, not refused.
          </div>
          <div style={{ marginTop: 6 }}>
            {allowed.map((tier) => (
              <span key={tier.code} style={{ marginRight: 12 }}>
                {tier.name}: <strong>up to {tier.max_discount_percent}%</strong>
              </span>
            ))}
          </div>
          {barred.length > 0 && (
            <div style={{ marginTop: 6 }}>
              Codes do <strong>not</strong> work at all on{' '}
              <strong>{barred.map((tier) => tier.name).join(', ')}</strong>.
            </div>
          )}
          <div className="muted small" style={{ marginTop: 6 }}>
            To change a ceiling, edit <span className="mono">max_discount_percent</span> in{' '}
            <span className="mono">backend/tiers.json</span> and restart the server.
          </div>
        </div>
      )}

      <div className="card">
        <h2>Make a new code</h2>
        <form onSubmit={create} noValidate>
          <ErrorBox error={formError} />
          <div className="field">
            <label htmlFor="coupon-name">Name (only staff see this)</label>
            <input
              id="coupon-name"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Launch week"
              required
              maxLength={60}
            />
          </div>
          <div className="field">
            <label htmlFor="coupon-code">Code the buyer types</label>
            <input
              id="coupon-code"
              className="mono"
              value={form.code}
              onChange={(e) =>
                setForm({ ...form, code: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '') })
              }
              placeholder="SAVE10"
              required
              maxLength={24}
            />
            <div className="field__hint">
              Letters and numbers only, 3 to 24 of them. Capital letters are used, so the buyer can
              type it either way.
            </div>
          </div>
          <div className="field">
            <label htmlFor="coupon-percent">Discount</label>
            <div className="input-group input-group--short">
              <input
                id="coupon-percent"
                inputMode="numeric"
                value={form.percent_off}
                onChange={(e) =>
                  setForm({ ...form, percent_off: e.target.value.replace(/\D/g, '').slice(0, 2) })
                }
                required
              />
              <span className="input-group__suffix">% off</span>
            </div>
            <div className="field__hint">Between 1% and 90%.</div>
          </div>
          <button type="submit" disabled={busy}>
            {busy && <Spinner />} Make this code
          </button>
        </form>
      </div>

      {note && <div className="notice notice--green" style={{ marginBottom: 14 }}>{note}</div>}
      <ErrorBox error={error} />

      {!rows ? (
        <Loading />
      ) : rows.length === 0 ? (
        <div className="card">No coupon codes yet.</div>
      ) : (
        <div className="table-wrap">
          <table className="orders">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Discount</th>
                <th>Used</th>
                <th>Given away</th>
                <th>On or off</th>
                <th>Made</th>
                <th>What you can do</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.code}>
                  <td className="mono">
                    <strong>{row.code}</strong>
                  </td>
                  <td>{row.name}</td>
                  <td>
                    <strong>{row.percent_off}%</strong>
                  </td>
                  <td>{row.times_used}</td>
                  <td className="amount-cell">{rupees(row.discount_given)}</td>
                  <td>
                    <span className={`badge ${row.active ? 'badge--green' : 'badge--grey'}`}>
                      {row.active ? 'On' : 'Off'}
                    </span>
                  </td>
                  <td>
                    {dateTime(row.created_at)}
                    <div className="muted small">by {row.created_by}</div>
                  </td>
                  <td>
                    <div className="row row--wrap">
                      <button
                        type="button"
                        className="btn--ghost btn--small"
                        disabled={working === row.code}
                        onClick={() => toggle(row)}
                      >
                        {working === row.code && <Spinner dark />}
                        {row.active ? 'Switch off' : 'Switch on'}
                      </button>
                      {row.times_used === 0 && (
                        <button
                          type="button"
                          className="btn--red btn--small"
                          disabled={working === row.code}
                          onClick={() => setDeleting(row)}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete this code?"
        confirmLabel="Yes, delete"
        confirmClass="btn--red"
        busy={Boolean(deleting) && working === deleting.code}
        onCancel={() => setDeleting(null)}
        onConfirm={remove}
      >
        {deleting && (
          <p>
            <strong className="mono">{deleting.code}</strong> has not been used yet, so it can be
            deleted. A code that has been used can only be switched off.
          </p>
        )}
      </ConfirmDialog>
    </Layout>
  )
}
