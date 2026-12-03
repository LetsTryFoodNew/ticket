// Staff login details kept in localStorage.
// Only the operations pages use this; buyers never log in.

const KEY = 'concert.staff'

export function saveStaff({ token, role, username }) {
  localStorage.setItem(KEY, JSON.stringify({ token, role, username }))
}

export function getStaff() {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function getToken() {
  return getStaff()?.token || null
}

export function getRole() {
  return getStaff()?.role || null
}

export function logout() {
  localStorage.removeItem(KEY)
}

// The buyer's last order, so the pay page and "My ticket" page can be
// opened again without typing the order ID.
const LAST_ORDER = 'concert.lastOrder'

export function saveLastOrder({ orderId, phone }) {
  localStorage.setItem(LAST_ORDER, JSON.stringify({ orderId, phone }))
}

export function getLastOrder() {
  try {
    const raw = localStorage.getItem(LAST_ORDER)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}
