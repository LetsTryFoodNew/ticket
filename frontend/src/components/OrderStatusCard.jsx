import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { dateTime, rupees } from '../format.js'
import StatusBadge from './StatusBadge.jsx'

/**
 * The buyer's order card. Used by the pay page and the "My ticket" page,
 * so both always say exactly the same thing.
 */
export default function OrderStatusCard({ order, phone, event }) {
  const { status } = order

  return (
    <>
      <div className="card">
        <div className="row row--between">
          <div>
            <div className="brand">Order</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>
              {order.order_id}
            </div>
          </div>
          <StatusBadge status={status} />
        </div>

        <table className="detail-list" style={{ marginTop: 10 }}>
          <tbody>
            <tr>
              <td>Name</td>
              <td>{order.name}</td>
            </tr>
            {order.tier_name && (
              <tr>
                <td>Ticket type</td>
                <td>
                  <strong>{order.tier_name}</strong>
                  {order.offer_name ? ` (${order.offer_name})` : ''}
                </td>
              </tr>
            )}
            <tr>
              <td>Tickets</td>
              <td>{order.quantity}</td>
            </tr>
            {order.discount > 0 && (
              <>
                <tr>
                  <td>Price</td>
                  <td className="muted">{rupees(order.full_amount)}</td>
                </tr>
                <tr>
                  <td>Coupon {order.coupon_code}</td>
                  <td style={{ color: 'var(--green)' }}>− {rupees(order.discount)}</td>
                </tr>
              </>
            )}
            <tr>
              <td>Amount</td>
              <td>
                <strong>{rupees(order.amount)}</strong>
              </td>
            </tr>
            {order.food_coupon > 0 && (
              <tr>
                <td>Food coupon</td>
                <td>
                  <span className="badge badge--green">
                    {rupees(order.coupon_value || order.food_coupon)}
                  </span>{' '}
                  to spend at the food stalls
                </td>
              </tr>
            )}
            {order.email && (
              <tr>
                <td>Email</td>
                <td>{order.email}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {status === 'awaiting_payment' && (
        <div className="card">
          <h2>Payment not done yet</h2>
          <p className="muted">We have not received your UPI reference number.</p>
          <Link to={`/pay/${order.order_id}`}>
            <button type="button" className="btn--block">Go to the payment page</button>
          </Link>
        </div>
      )}

      {status === 'pending' && (
        <div className="card">
          <div className="notice notice--warn">
            <strong>We are checking your payment.</strong>
            <p style={{ margin: '6px 0 0' }}>
              {order.email
                ? `Your ticket will come to ${order.email} within a few hours.`
                : 'Your ticket will appear on this page within a few hours.'}{' '}
              You can keep this page open — it checks again every 20 seconds.
            </p>
          </div>
        </div>
      )}

      {status === 'approved' && order.ticket && (
        <div className="card">
          <h2>Your ticket</h2>
          <div className="qr-box qr-box--ticket">
            <img src={order.ticket.qr_png} alt="Your ticket QR code" />
          </div>
          <table className="detail-list">
            <tbody>
              <tr>
                <td>Ticket ID</td>
                <td className="mono">{order.ticket.ticket_id}</td>
              </tr>
              <tr>
                <td>Seats</td>
                <td>{order.ticket.seats}</td>
              </tr>
              {event && (
                <>
                  <tr>
                    <td>Show</td>
                    <td>{event.name}</td>
                  </tr>
                  <tr>
                    <td>Date and time</td>
                    <td>{dateTime(event.date)}</td>
                  </tr>
                  <tr>
                    <td>Place</td>
                    <td>{event.venue}</td>
                  </tr>
                </>
              )}
              <tr>
                <td>Ticket status</td>
                <td>
                  <StatusBadge status={order.ticket.status} />
                </td>
              </tr>
            </tbody>
          </table>

          <a href={api.ticketPngUrl(order.order_id, phone)} download>
            <button type="button" className="btn--block" style={{ marginTop: 8 }}>
              Download ticket
            </button>
          </a>
          <p className="muted center" style={{ marginTop: 10 }}>
            Show this QR at the gate. It works only once, so do not share it.
          </p>
        </div>
      )}

      {status === 'rejected' && (
        <div className="card">
          <h2>We could not find your payment</h2>
          <div className="error-box" role="alert">
            {order.reject_reason || 'Payment not found.'}
          </div>
          <p>
            If you did pay, please write to us with the date, the amount and the UPI app you
            paid from, and we will check again.
          </p>
          <Link to="/">
            <button type="button" className="btn--ghost btn--block">Book again</button>
          </Link>
        </div>
      )}

      {status === 'expired' && (
        <div className="card">
          <h2>This order expired</h2>
          <p className="muted">
            The payment time ran out, so the seats were given back. No money was taken.
          </p>
          <Link to="/">
            <button type="button" className="btn--block">Buy again</button>
          </Link>
        </div>
      )}
    </>
  )
}
