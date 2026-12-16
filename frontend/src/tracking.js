// First-party consent and ad-click capture shared across *.arambh-group.com.
// No GTM script is loaded and no ad identifiers are stored until consent.

const GTM_ID = 'GTM-N9LQJN3C'
const CLARITY_ID = 'ztvv6w6dlo'
const CONSENT_COOKIE = 'arambh_consent'
const ATTR_COOKIE = 'arambh_attribution'
const PARAMS = [
  'gclid',
  'gbraid',
  'wbraid',
  'fbclid',
  'utm_source',
  'utm_medium',
  'utm_campaign',
  'utm_term',
  'utm_content',
]

function domainSuffix() {
  return /(^|\.)arambh-group\.com$/i.test(window.location.hostname)
    ? '; Domain=.arambh-group.com'
    : ''
}

function setCookie(name, value, maxAge) {
  const secure = window.location.protocol === 'https:' ? '; Secure' : ''
  document.cookie =
    `${name}=${encodeURIComponent(value)}; Path=/; Max-Age=${maxAge}; SameSite=Lax` +
    domainSuffix() +
    secure
}

function getCookie(name) {
  const prefix = `${name}=`
  for (const part of document.cookie.split(';')) {
    const item = part.trim()
    if (item.startsWith(prefix)) {
      try {
        return decodeURIComponent(item.slice(prefix.length))
      } catch {
        return item.slice(prefix.length)
      }
    }
  }
  return ''
}

function ensureGtag() {
  window.dataLayer = window.dataLayer || []
  if (typeof window.gtag !== 'function') {
    window.gtag = function gtag() {
      window.dataLayer.push(arguments)
    }
  }
  return window.gtag
}

export function getConsent() {
  const value = getCookie(CONSENT_COOKIE)
  return value === 'granted' || value === 'denied' ? value : null
}

export function readAttribution() {
  const raw = getCookie(ATTR_COOKIE)
  if (!raw) return {}
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

export function captureAttribution() {
  const attrs = { ...readAttribution() }
  const params = new URLSearchParams(window.location.search)
  for (const key of PARAMS) {
    const value = params.get(key)
    if (value) attrs[key] = value
  }
  const fbp = getCookie('_fbp')
  const fbc = getCookie('_fbc')
  if (fbp) attrs.fbp = fbp
  if (fbc) {
    attrs.fbc = fbc
  } else if (attrs.fbclid) {
    attrs.fbc = `fb.1.${Date.now()}.${attrs.fbclid}`
  }
  attrs.page_url = window.location.href
  setCookie(ATTR_COOKIE, JSON.stringify(attrs), 90 * 24 * 60 * 60)
  return attrs
}

function clearAttribution() {
  setCookie(ATTR_COOKIE, '', 0)
}

function loadGtm() {
  if (window.__arambhGtmLoaded || !GTM_ID) return
  window.__arambhGtmLoaded = true
  window.dataLayer.push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' })
  const script = document.createElement('script')
  script.async = true
  script.src = `https://www.googletagmanager.com/gtm.js?id=${encodeURIComponent(GTM_ID)}`
  document.head.appendChild(script)
}

function loadClarity() {
  if (window.__arambhClarityLoaded || !CLARITY_ID) return
  window.__arambhClarityLoaded = true
  window.clarity =
    window.clarity ||
    function clarity() {
      ;(window.clarity.q = window.clarity.q || []).push(arguments)
    }
  window.clarity('consent', true)
  const script = document.createElement('script')
  script.async = true
  script.src = `https://www.clarity.ms/tag/${CLARITY_ID}`
  document.head.appendChild(script)
}

function consentUpdate(granted) {
  const gtag = ensureGtag()
  const state = granted ? 'granted' : 'denied'
  gtag('consent', 'update', {
    ad_storage: state,
    ad_user_data: state,
    ad_personalization: state,
    analytics_storage: state,
  })
}

export function setConsent(granted) {
  ensureGtag()
  setCookie(CONSENT_COOKIE, granted ? 'granted' : 'denied', 180 * 24 * 60 * 60)
  if (granted) {
    consentUpdate(true)
    loadGtm()
    loadClarity()
    captureAttribution()
  } else {
    consentUpdate(false)
    if (window.__arambhClarityLoaded && typeof window.clarity === 'function') {
      window.clarity('consent', false)
    }
    clearAttribution()
  }
}

export function initTracking() {
  ensureGtag()
  if (getConsent() === 'granted') {
    consentUpdate(true)
    loadGtm()
    loadClarity()
    captureAttribution()
  }
}

export function attributionForOrder(consented) {
  if (!consented || getConsent() !== 'granted') return {}
  const attrs = captureAttribution()
  const allowed = [...PARAMS, 'fbp', 'fbc', 'page_url']
  const out = {}
  for (const key of allowed) {
    if (attrs[key]) out[key] = attrs[key]
  }
  return out
}

export function pushLead(order) {
  if (getConsent() !== 'granted') return
  ensureGtag()
  window.dataLayer.push({
    event: 'lead',
    event_id: order.order_id,
    value: order.amount,
    currency: 'INR',
  })
}
