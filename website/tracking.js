// Consent-gated direct Meta Pixel and first-party click capture for arambh-group.com.
// The attribution cookie is shared with ticket.arambh-group.com.

;(function () {
  'use strict'

  var CLARITY_ID = 'ztvv6w6dlo'
  var CONSENT_COOKIE = 'arambh_consent'
  var ATTR_COOKIE = 'arambh_attribution'
  var PARAMS = [
    'gclid', 'gbraid', 'wbraid', 'fbclid',
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
  ]
  var pixelInitialized = false
  var pixelConfigLoaded = false
  var pixelConfigLoading = false
  var pixelConfigCallbacks = []
  var pendingMetaEvents = []

  function apiBase() {
    var host = window.location.hostname
    if (host === 'localhost' || host === '127.0.0.1') return 'http://localhost:8000'
    return 'https://ticket.arambh-group.com'
  }

  function domainSuffix() {
    return /(^|\.)arambh-group\.com$/i.test(window.location.hostname)
      ? '; Domain=.arambh-group.com'
      : ''
  }

  function setCookie(name, value, maxAge) {
    var secure = window.location.protocol === 'https:' ? '; Secure' : ''
    document.cookie =
      name + '=' + encodeURIComponent(value) +
      '; Path=/; Max-Age=' + maxAge + '; SameSite=Lax' + domainSuffix() + secure
  }

  function getCookie(name) {
    var prefix = name + '='
    var parts = document.cookie.split(';')
    for (var i = 0; i < parts.length; i++) {
      var item = parts[i].trim()
      if (item.indexOf(prefix) === 0) {
        try {
          return decodeURIComponent(item.slice(prefix.length))
        } catch (e) {
          return item.slice(prefix.length)
        }
      }
    }
    return ''
  }

  function gtag() {
    window.dataLayer = window.dataLayer || []
    window.dataLayer.push(arguments)
  }

  function getConsent() {
    var value = getCookie(CONSENT_COOKIE)
    return value === 'granted' || value === 'denied' ? value : null
  }

  function readAttribution() {
    var raw = getCookie(ATTR_COOKIE)
    if (!raw) return {}
    try {
      var parsed = JSON.parse(raw)
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
    } catch (e) {
      return {}
    }
  }

  function captureAttribution() {
    var attrs = readAttribution()
    var params = new URLSearchParams(window.location.search)
    for (var i = 0; i < PARAMS.length; i++) {
      var key = PARAMS[i]
      var value = params.get(key)
      if (value) attrs[key] = value
    }
    var fbp = getCookie('_fbp')
    var fbc = getCookie('_fbc')
    if (fbp) attrs.fbp = fbp
    if (fbc) {
      attrs.fbc = fbc
    } else if (attrs.fbclid) {
      attrs.fbc = 'fb.1.' + Date.now() + '.' + attrs.fbclid
    }
    attrs.page_url = window.location.href
    setCookie(ATTR_COOKIE, JSON.stringify(attrs), 90 * 24 * 60 * 60)
  }

  function consentUpdate(granted) {
    var state = granted ? 'granted' : 'denied'
    gtag('consent', 'update', {
      ad_storage: state,
      ad_user_data: state,
      ad_personalization: state,
      analytics_storage: state,
    })
  }

  function loadClarity() {
    if (window.__arambhClarityLoaded || !CLARITY_ID) return
    window.__arambhClarityLoaded = true
    window.clarity = window.clarity || function () {
      (window.clarity.q = window.clarity.q || []).push(arguments)
    }
    window.clarity('consent', true)
    var script = document.createElement('script')
    script.async = true
    script.src = 'https://www.clarity.ms/tag/' + CLARITY_ID
    document.head.appendChild(script)
  }

  function configuredPixelId() {
    if (window.__ARAMBH_META_PIXEL_ID__ !== undefined) {
      return String(window.__ARAMBH_META_PIXEL_ID__).trim()
    }
    var meta = document.querySelector('meta[name="meta-pixel-id"]')
    return meta && meta.content ? meta.content.trim() : ''
  }

  function withPixelId(callback) {
    var direct = configuredPixelId()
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
    var script = document.createElement('script')
    script.async = true
    script.src = apiBase() + '/api/tracking-config.js'
    var finish = function () {
      pixelConfigLoading = false
      pixelConfigLoaded = true
      var id = configuredPixelId()
      var callbacks = pixelConfigCallbacks
      pixelConfigCallbacks = []
      for (var i = 0; i < callbacks.length; i++) callbacks[i](id)
    }
    script.onload = finish
    script.onerror = finish
    document.head.appendChild(script)
  }

  function ensureFbq() {
    if (typeof window.fbq === 'function') return window.fbq
    var fbq = function () {
      if (fbq.callMethod) fbq.callMethod.apply(fbq, arguments)
      else fbq.queue.push(arguments)
    }
    if (!window._fbq) window._fbq = fbq
    fbq.push = fbq
    fbq.loaded = true
    fbq.version = '2.0'
    fbq.queue = []
    window.fbq = fbq
    var script = document.createElement('script')
    script.async = true
    script.src = 'https://connect.facebook.net/en_US/fbevents.js'
    document.head.appendChild(script)
    return fbq
  }

  function flushPendingMeta() {
    var queued = pendingMetaEvents
    pendingMetaEvents = []
    var fbq = ensureFbq()
    for (var i = 0; i < queued.length; i++) {
      fbq('track', queued[i].eventName, queued[i].params || {}, queued[i].options || {})
    }
  }

  function metaTrack(eventName, params, options) {
    if (getConsent() !== 'granted') return
    if (!pixelInitialized) {
      pendingMetaEvents.push({ eventName: eventName, params: params, options: options })
      initMetaPixel()
      return
    }
    if (typeof window.fbq === 'function') {
      window.fbq('track', eventName, params || {}, options || {})
    }
  }

  function initMetaPixel() {
    if (getConsent() !== 'granted') return
    withPixelId(function (pixelId) {
      if (!pixelId || getConsent() !== 'granted') return
      var fbq = ensureFbq()
      if (!pixelInitialized) {
        fbq('consent', 'grant')
        fbq('init', pixelId)
        pixelInitialized = true
      } else {
        fbq('consent', 'grant')
      }
      metaTrack('PageView', {}, {})
      flushPendingMeta()
    })
  }

  function applyConsent(granted) {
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
      if (pixelInitialized && typeof window.fbq === 'function') {
        window.fbq('consent', 'revoke')
      }
      setCookie(ATTR_COOKIE, '', 0)
    }
  }

  function showBanner() {
    if (document.getElementById('privacy-consent-banner')) return
    var box = document.createElement('div')
    box.id = 'privacy-consent-banner'
    box.className = 'consent-banner'
    box.setAttribute('role', 'dialog')
    box.setAttribute('aria-label', 'Privacy choice')
    box.innerHTML =
      '<p>We use ad and analytics cookies to measure ticket bookings. ' +
      'You can say no and the site still works. ' +
      '<a href="#privacy">Privacy policy</a></p>' +
      '<div class="consent-banner__actions">' +
      '<button type="button" class="btn btn--ghost btn--sm" data-consent="denied">Reject</button>' +
      '<button type="button" class="btn btn--solid btn--sm" data-consent="granted">Accept</button>' +
      '</div>'
    box.addEventListener('click', function (event) {
      var button = event.target.closest('[data-consent]')
      if (!button) return
      applyConsent(button.getAttribute('data-consent') === 'granted')
      box.remove()
    })
    document.body.appendChild(box)
  }

  var choice = getConsent()
  if (choice === 'granted') {
    consentUpdate(true)
    loadClarity()
    captureAttribution()
    initMetaPixel()
  } else {
    consentUpdate(false)
    if (choice !== 'denied') showBanner()
  }
})()
