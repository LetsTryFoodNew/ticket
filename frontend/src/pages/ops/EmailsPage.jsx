import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner, { Loading } from '../../components/Spinner.jsx'
import StatusBadge from '../../components/StatusBadge.jsx'
import { clockTime, timeAgo } from '../../format.js'

// Plain English for the `kind` column.
const KINDS = {
  order_received: 'payment received',
  ticket: 'ticket email',
  rejected: 'rejected',
  whatsapp_ticket: 'ticket on WhatsApp',
}

export default function EmailsPage() {
  const [rows, setRows] = useState(null)
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState(null)
  const [resending, setResending] = useState(null)
  const [note, setNote] = useState(null)

  const load = useCallback(async () => {
    try {
      setRows(await api.emails())
    } catch (err) {
      setError(err)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function open(row) {
    setError(null)
    try {
      setSelected(await api.email(row.id))
    } catch (err) {
      setError(err)
    }
  }

  async function resend(row) {
    setResending(row.id)
    setNote(null)
    setError(null)
    try {
      const answer =
        row.kind === 'whatsapp_ticket'
          ? await api.sendWhatsapp(row.order_id)
          : await api.resendTicket(row.order_id)
      setNote(answer.detail)
      await load()
    } catch (err) {
      setError(err)
    } finally {
      setResending(null)
    }
  }

  return (
    <Layout wide ops>
      <h1>Emails</h1>
      <p className="muted">
        Every email the system made, and every WhatsApp message. In outbox mode emails are not
        really sent — this page is the demo mailbox.
      </p>
      <ErrorBox error={error} />
      {note && <div className="notice notice--green" style={{ marginBottom: 14 }}>{note}</div>}

      {!rows ? (
        <Loading />
      ) : rows.length === 0 ? (
        <div className="card">No emails yet.</div>
      ) : (
        <div className="email-layout">
          <div className="email-list">
            {rows.map((row) => (
              <div key={row.id}>
                <button
                  type="button"
                  className={`email-item${selected?.id === row.id ? ' email-item--active' : ''}`}
                  onClick={() => open(row)}
                >
                  <div className="row row--between">
                    <strong style={{ fontSize: 15 }}>
                      {row.kind === 'whatsapp_ticket' ? `+${row.to_address}` : row.to_address}
                    </strong>
                    <StatusBadge status={row.status} />
                  </div>
                  <div style={{ fontSize: 14 }}>{row.subject}</div>
                  <div className="muted small">
                    {clockTime(row.created_at)} · {timeAgo(row.created_at)} · {KINDS[row.kind] ?? row.kind} ·{' '}
                    {row.order_id}
                  </div>
                  {row.error && <div className="small" style={{ color: 'var(--red)' }}>{row.error}</div>}
                </button>
                {row.status === 'failed' && (row.kind === 'ticket' || row.kind === 'whatsapp_ticket') && (
                  <div style={{ padding: '8px 12px' }}>
                    <button
                      type="button"
                      className="btn--ghost btn--small"
                      onClick={() => resend(row)}
                      disabled={resending === row.id}
                    >
                      {resending === row.id && <Spinner dark />}{' '}
                      {row.kind === 'whatsapp_ticket' ? 'Send on WhatsApp again' : 'Resend ticket'}
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="email-preview">
            {selected ? (
              <>
                <div style={{ padding: 12, borderBottom: '1px solid var(--line)' }}>
                  <strong>{selected.subject}</strong>
                  <div className="muted small">To: {selected.to_address}</div>
                </div>
                {/* sandbox: the email HTML contains buyer text, so it may never
                    run scripts inside the operations page. */}
                <iframe
                  title="Email preview"
                  sandbox=""
                  srcDoc={selected.html_preview}
                />
              </>
            ) : (
              <div className="loading-block">Choose an email to see it.</div>
            )}
          </div>
        </div>
      )}
    </Layout>
  )
}
