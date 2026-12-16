// Consent-gated GTM and first-party click capture for arambh-group.com.
// The attribution cookie is shared with ticket.arambh-group.com.

;(function () {
  'use strict'

  var GTM_ID = 'GTM-N9LQJN3C'
  var CLARITY_ID = 'ztvv6w6dlo'
  var CONSENT_COOKIE = 'arambh_consent'
  var ATTR_COOKIE = 'arambh_attribution'
  var PARAMS = [
    'gclid', 'gbraid', 'wbraid', 'fbclid',
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
  ]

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

  function loadGtm() {
    if (window.__arambhGtmLoaded || !GTM_ID) return
    window.__arambhGtmLoaded = true
    window.dataLayer = window.dataLayer || []
    window.dataLayer.push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' })
    var script = document.createElement('script')
    script.async = true
    script.src = 'https://www.googletagmanager.com/gtm.js?id=' + encodeURIComponent(GTM_ID)
    document.head.appendChild(script)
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

  function applyConsent(granted) {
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
    loadGtm()
    loadClarity()
    captureAttribution()
  } else {
    consentUpdate(false)
    if (choice !== 'denied') showBanner()
  }
})()
