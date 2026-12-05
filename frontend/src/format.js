// Small helpers for showing money and time the Indian way.

const rupeeFormatter = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})

/** 1000 -> "₹1,000" */
export function rupees(amount) {
  if (amount === null || amount === undefined) return ''
  return rupeeFormatter.format(amount)
}

const dateFormatter = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
  hour12: true,
  timeZone: 'Asia/Kolkata',
})

const timeFormatter = new Intl.DateTimeFormat('en-IN', {
  hour: 'numeric',
  minute: '2-digit',
  hour12: true,
  timeZone: 'Asia/Kolkata',
})

/** "2026-12-20T19:00:00+05:30" -> "20 Dec 2026, 7:00 pm" (always IST) */
export function dateTime(value) {
  if (!value) return ''
  return dateFormatter.format(new Date(value)).replace(',', ',')
}

const longDateFormatter = new Intl.DateTimeFormat('en-IN', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  timeZone: 'Asia/Kolkata',
})

/** "2026-12-25T19:00:00+05:30" -> "Friday, 25 December 2026" */
export function longDate(value) {
  if (!value) return ''
  return longDateFormatter.format(new Date(value))
}

/** Only the time, in capitals for the poster: "7:00 PM" */
export function posterTime(value) {
  if (!value) return ''
  return timeFormatter.format(new Date(value)).replace(/\b(am|pm)\b/i, (m) => m.toUpperCase())
}

/** Only the clock time, e.g. "7:42 pm" */
export function clockTime(value) {
  if (!value) return ''
  return timeFormatter.format(new Date(value))
}

/** "5 min ago", "just now", "2 hours ago" */
export function timeAgo(value) {
  if (!value) return ''
  const seconds = Math.floor((Date.now() - new Date(value).getTime()) / 1000)
  if (seconds < 60) return 'just now'
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} hour${hours > 1 ? 's' : ''} ago`
  const days = Math.floor(hours / 24)
  return `${days} day${days > 1 ? 's' : ''} ago`
}

/** Seconds left until a time, as "29:41". Never goes below 0. */
export function countdown(untilIso) {
  const left = Math.max(0, Math.floor((new Date(untilIso).getTime() - Date.now()) / 1000))
  const minutes = String(Math.floor(left / 60)).padStart(2, '0')
  const seconds = String(left % 60).padStart(2, '0')
  return { left, text: `${minutes}:${seconds}` }
}

/** True on a phone, where the "Open UPI app" button makes sense. */
export function isMobile() {
  return /android|iphone|ipad|ipod|mobile/i.test(navigator.userAgent)
}
