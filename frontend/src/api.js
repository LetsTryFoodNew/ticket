// One place for every call to the server.
//
// * adds the staff Bearer token on /api/admin and /api/gate calls
// * turns an error answer into an Error with the server's simple message
// * logs the staff member out on 401, as section 11 asks

import { getToken, logout } from './auth.js'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function needsToken(path) {
  return path.startsWith('/api/admin') || path.startsWith('/api/gate')
}

async function request(path, { method = 'GET', body, auth } = {}) {
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const useToken = auth === undefined ? needsToken(path) : auth
  if (useToken) {
    const token = getToken()
    if (token) headers.Authorization = `Bearer ${token}`
  }

  let response
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('Cannot reach the server. Please check your internet.', 0)
  }

  if (response.status === 401 && useToken) {
    // The token is gone or too old: log out and go back to the login page.
    logout()
    if (!window.location.pathname.endsWith('/ops/login')) {
      window.location.assign('/ops/login')
    }
  }

  if (!response.ok) {
    let detail = 'Something went wrong. Please try again.'
    try {
      const data = await response.json()
      if (typeof data?.detail === 'string') detail = data.detail
    } catch {
      /* the answer was not JSON; keep the simple message */
    }
    throw new ApiError(detail, response.status)
  }

  if (response.status === 204) return null
  return response.json()
}

export const api = {
  // ---- buyer ----
  getEvent: () => request('/api/event'),
  createOrder: (order) => request('/api/orders', { method: 'POST', body: order }),
  getOrder: (orderId, phone) =>
    request(`/api/orders/${encodeURIComponent(orderId)}?phone=${encodeURIComponent(phone)}`),
  // The buyer only says "I have paid". No reference number is asked for -
  // the operator matches the payment by name, phone number and amount.
  markPaid: (orderId, phone) =>
    request(`/api/orders/${encodeURIComponent(orderId)}/paid`, {
      method: 'POST',
      body: { phone },
    }),
  // Asks the server what a discount code is worth. The browser never works
  // out a discount itself: it only shows what the server says.
  checkCoupon: ({ code, tier, offer, quantity, food_coupon }) =>
    request('/api/coupons/check', {
      method: 'POST',
      body: { code, tier, offer, quantity, food_coupon },
      auth: false,
    }),
  findTicket: (phone, name) =>
    request('/api/find-ticket', { method: 'POST', body: { phone, name }, auth: false }),
  ticketPngUrl: (orderId, phone) =>
    `/api/orders/${encodeURIComponent(orderId)}/ticket.png?phone=${encodeURIComponent(phone)}`,

  // ---- staff ----
  login: (username, password) =>
    request('/api/auth/login', { method: 'POST', body: { username, password }, auth: false }),
  opsConfig: () => request('/api/admin/config'),
  stats: () => request('/api/admin/stats'),
  orders: ({ status, q } = {}) => {
    const params = new URLSearchParams()
    if (status && status !== 'all') params.set('status', status)
    if (q) params.set('q', q)
    const query = params.toString()
    return request(`/api/admin/orders${query ? `?${query}` : ''}`)
  },
  // The 12-digit reference number from the operator's bank app is required.
  approve: (orderId, utr) =>
    request(`/api/admin/orders/${orderId}/approve`, {
      method: 'POST',
      body: { utr },
    }),
  reject: (orderId, reason) =>
    request(`/api/admin/orders/${orderId}/reject`, { method: 'POST', body: { reason } }),
  alerts: () => request('/api/admin/alerts'),
  retryConversions: () => request('/api/admin/conversions/retry', { method: 'POST' }),
  resendTicket: (orderId) =>
    request(`/api/admin/orders/${orderId}/resend-ticket`, { method: 'POST' }),
  sendWhatsapp: (orderId) =>
    request(`/api/admin/orders/${orderId}/send-whatsapp`, { method: 'POST' }),
  cancelTicket: (ticketId, reason) =>
    request(`/api/admin/tickets/${ticketId}/cancel`, { method: 'POST', body: { reason } }),
  coupons: () => request('/api/admin/coupons'),
  createCoupon: ({ name, code, percent_off }) =>
    request('/api/admin/coupons', { method: 'POST', body: { name, code, percent_off } }),
  setCouponActive: (code, active) =>
    request(`/api/admin/coupons/${encodeURIComponent(code)}/active`, {
      method: 'POST',
      body: { active },
    }),
  deleteCoupon: (code) =>
    request(`/api/admin/coupons/${encodeURIComponent(code)}`, { method: 'DELETE' }),
  emails: () => request('/api/admin/emails'),
  email: (id) => request(`/api/admin/emails/${id}`),
  scans: (limit = 50) => request(`/api/admin/scans?limit=${limit}`),
  scan: (qrText) => request('/api/gate/scan', { method: 'POST', body: { qr_text: qrText } }),
}
