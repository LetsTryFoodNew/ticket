// "Send on WhatsApp" — the operator taps the button, WhatsApp opens with the
// message already written, and they press send.
//
// Nothing is sent by the server: no WhatsApp Business account, no cost.
// The link uses wa.me, which opens the phone app or WhatsApp Web.

import { dateTime, rupees } from './format.js'

const COUNTRY_CODE = '91' // India: the app only takes 10-digit Indian numbers

/** The page's own address, so the link also works through a tunnel. */
export function siteOrigin() {
  return typeof window === 'undefined' ? '' : window.location.origin
}

/** True while the site is only on this computer, so links will not open on a phone. */
export function isLocalSite() {
  return /^https?:\/\/(localhost|127\.0\.0\.1)/.test(siteOrigin())
}

/** The message the operator sends for an approved order. */
export function ticketMessage(row, event) {
  const lines = [
    `Hello ${row.name},`,
    '',
    `Your payment of ${rupees(row.amount)} is confirmed. Here is your ticket${
      event ? ` for ${event.name}` : ''
    }.`,
    '',
    `Ticket ID: ${row.ticket_id}`,
    `Seats: ${row.quantity}`,
  ]
  if (event) {
    lines.push(`When: ${dateTime(event.date)}`, `Where: ${event.venue}`)
  }
  lines.push(
    '',
    'Open your ticket (QR code):',
    `${siteOrigin()}/ticket/${row.order_id}`,
    '',
    'Show the QR code at the gate. It works only once, so please do not share it.',
    'The same ticket is also in your email.'
  )
  return lines.join('\n')
}

/** wa.me link for one approved order. */
export function whatsappLink(row, event) {
  const number = `${COUNTRY_CODE}${String(row.phone).replace(/\D/g, '').slice(-10)}`
  return `https://wa.me/${number}?text=${encodeURIComponent(ticketMessage(row, event))}`
}
