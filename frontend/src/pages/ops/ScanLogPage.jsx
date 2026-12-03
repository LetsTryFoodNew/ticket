import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import StatusBadge from '../../components/StatusBadge.jsx'
import { Loading } from '../../components/Spinner.jsx'
import { clockTime, timeAgo } from '../../format.js'

export default function ScanLogPage() {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(() => {
    api.scans(50).then(setRows).catch(setError)
  }, [])

  useEffect(() => {
    load()
    const timer = setInterval(load, 15000)
    return () => clearInterval(timer)
  }, [load])

  return (
    <Layout wide ops>
      <h1>Scan log</h1>
      <p className="muted">The last 50 scans at the gate. Newest first.</p>
      <ErrorBox error={error} />

      {!rows ? (
        <Loading />
      ) : rows.length === 0 ? (
        <div className="card">No scans yet.</div>
      ) : (
        <div className="table-wrap">
          <table className="orders">
            <thead>
              <tr>
                <th>Time</th>
                <th>Result</th>
                <th>Ticket</th>
                <th>Scanned by</th>
                <th>What was scanned</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>
                    {clockTime(row.created_at)}
                    <div className="muted small">{timeAgo(row.created_at)}</div>
                  </td>
                  <td>
                    <StatusBadge status={row.result} />
                  </td>
                  <td className="mono">{row.ticket_id || '—'}</td>
                  <td>{row.scanned_by}</td>
                  <td className="mono small" style={{ wordBreak: 'break-all', maxWidth: 280 }}>
                    {row.raw_text}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Layout>
  )
}
