// First-party consent, attribution capture and direct Meta Pixel for the
// booking app. No Pixel script, fbq call or ad identifier exists until consent.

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

let pixelInitialized = false
let pixelConfigLoaded = false
let pixelConfigLoading = false
let pixelConfigCallbacks = []
let pendingMetaEvents = []
let lastPagePath = null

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

function configuredPixelId() {
  if (window.__ARAMBH_META_PIXEL_ID__ !== undefined) {
    return String(window.__ARAMBH_META_PIXEL_ID__).trim()
  }
  const meta = document.querySelector('meta[name="meta-pixel-id"]')
  return meta && meta.content ? meta.content.trim() : ''
}

function withPixelId(callback) {
  const direct = configuredPixelId()
  if (direct) {
    callback(direct)
    return
  }
  if (pixelConfigLoaded) {
    callback('')
    return
  }
  pixelConfigCallbacks.push(callback)
  if (pixelConfigLoading) return
  pixelConfigLoading = true
  const script = document.createElement('script')
  script.async = true
  script.src = '/api/tracking-config.js'
  const finish = () => {
    pixelConfigLoading = false
    pixelConfigLoaded = true
    const id = configuredPixelId()
    const callbacks = pixelConfigCallbacks
    pixelConfigCallbacks = []
    callbacks.forEach((cb) => cb(id))
  }
  script.onload = finish
  script.onerror = finish
  document.head.appendChild(script)
}

function ensureFbq() {
  if (typeof window.fbq === 'function') return window.fbq
  const fbq = function fbq() {
    if (fbq.callMethod) fbq.callMethod.apply(fbq, arguments)
    else fbq.queue.push(arguments)
  }
  if (!window._fbq) window._fbq = fbq
  fbq.push = fbq
  fbq.loaded = true
  fbq.version = '2.0'
  fbq.queue = []
  window.fbq = fbq
  const script = document.createElement('script')
  script.async = true
  script.src = 'https://connect.facebook.net/en_US/fbevents.js'
  document.head.appendChild(script)
  return fbq
}

function flushPendingMeta() {
  const queued = pendingMetaEvents
  pendingMetaEvents = []
  const fbq = ensureFbq()
  for (const item of queued) {
    fbq('track', item.eventName, item.params || {}, item.options || {})
  }
}

function metaTrack(eventName, params, options) {
  if (getConsent() !== 'granted') return
  if (!pixelInitialized) {
    pendingMetaEvents.push({ eventName, params, options })
    initMetaPixel()
    return
  }
  if (typeof window.fbq === 'function') {
    window.fbq('track', eventName, params || {}, options || {})
  }
}

function initMetaPixel() {
  if (getConsent() !== 'granted') return
  withPixelId((pixelId) => {
    if (!pixelId || getConsent() !== 'granted') return
    const fbq = ensureFbq()
    if (!pixelInitialized) {
      fbq('consent', 'grant')
      fbq('init', pixelId)
      pixelInitialized = true
    } else {
      fbq('consent', 'grant')
    }
    trackPageView()
    flushPendingMeta()
  })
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
    loadClarity()
    captureAttribution()
    initMetaPixel()
  } else {
    consentUpdate(false)
    if (window.__arambhClarityLoaded && typeof window.clarity === 'function') {
      window.clarity('consent', false)
    }
    pendingMetaEvents = []
    lastPagePath = null
    if (pixelInitialized && typeof window.fbq === 'function') {
      window.fbq('consent', 'revoke')
    }
    clearAttribution()
  }
}

export function initTracking() {
  ensureGtag()
  if (getConsent() === 'granted') {
    consentUpdate(true)
    loadClarity()
    captureAttribution()
    initMetaPixel()
  }
}

export function trackPageView() {
  if (getConsent() !== 'granted') return
  const path = `${window.location.pathname}${window.location.search}`
  if (lastPagePath === path) return
  lastPagePath = path
  metaTrack('PageView', {}, {})
}

export function trackViewContent(params) {
  metaTrack('ViewContent', params || {}, {})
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

export function pushLead(order, details = {}) {
  if (getConsent() !== 'granted') return
  const params = {
    value: order.amount,
    currency: 'INR',
    content_name: details.content_name || 'Ajay Hooda Live Concert',
    content_ids: details.content_ids || [order.order_id],
    content_type: 'product',
  }
  metaTrack('Lead', params, { eventID: order.order_id })
}
