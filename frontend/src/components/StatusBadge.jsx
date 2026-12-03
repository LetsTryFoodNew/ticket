// Colours follow section 12:
// green = approved / valid, yellow = pending, red = rejected, grey = expired.

const LOOKS = {
  awaiting_payment: { label: 'Payment not done', className: 'badge--grey' },
  pending: { label: 'Checking payment', className: 'badge--yellow' },
  approved: { label: 'Approved', className: 'badge--green' },
  rejected: { label: 'Rejected', className: 'badge--red' },
  expired: { label: 'Expired', className: 'badge--grey' },

  unused: { label: 'Not used yet', className: 'badge--green' },
  used: { label: 'Checked in', className: 'badge--grey' },
  cancelled: { label: 'Cancelled', className: 'badge--orange' },

  saved: { label: 'In outbox', className: 'badge--grey' },
  sent: { label: 'Sent', className: 'badge--green' },
  failed: { label: 'Failed', className: 'badge--red' },

  VALID: { label: 'Valid', className: 'badge--green' },
  ALREADY_USED: { label: 'Already used', className: 'badge--red' },
  FAKE: { label: 'Fake', className: 'badge--red' },
  CANCELLED: { label: 'Cancelled', className: 'badge--orange' },
}

export default function StatusBadge({ status }) {
  const look = LOOKS[status] || { label: status, className: 'badge--grey' }
  return <span className={`badge ${look.className}`}>{look.label}</span>
}
