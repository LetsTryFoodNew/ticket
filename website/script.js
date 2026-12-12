/* Arambh Group website — two small jobs, no framework.
   1. remember the dark / light choice
   2. show the real prices, if the ticket server answers */

;(function () {
  'use strict'

  // ---------- theme ----------
  // The theme is already set by the inline script in <head>, before the first
  // paint, so there is no white flash. This only handles the button.
  var root = document.documentElement
  var toggle = document.getElementById('theme-toggle')

  function apply(theme) {
    root.dataset.theme = theme
    if (toggle) toggle.setAttribute('aria-pressed', String(theme === 'light'))
    var meta = document.querySelector('meta[name="theme-color"]')
    if (meta) meta.setAttribute('content', theme === 'light' ? '#f8f3ec' : '#17120e')
  }

  apply(root.dataset.theme || 'dark')

  if (toggle) {
    toggle.addEventListener('click', function () {
      var next = root.dataset.theme === 'light' ? 'dark' : 'light'
      apply(next)
      try {
        localStorage.setItem('theme', next)
      } catch (e) {
        /* private mode: the choice just will not be remembered */
      }
    })
  }

  // ---------- live prices ----------
  // The prices below are written into the HTML, so the page is correct and
  // readable with no JavaScript and no server. This only refreshes them, and
  // only if the ticket server answers. The booking site is the one place
  // where a price is ever decided; this is a copy for the poster.
  //
  // How many tickets are left is deliberately NOT shown anywhere. The number
  // only ever worries a buyer, and a wrong one (this page is cached) is worse
  // than none.
  var TICKETS = 'https://ticket.arambh-group.com'

  function money(rupees) {
    try {
      return new Intl.NumberFormat('en-IN', {
        style: 'currency',
        currency: 'INR',
        maximumFractionDigits: 0,
      }).format(rupees)
    } catch (e) {
      return '₹' + rupees
    }
  }

  function put(selector, text) {
    var nodes = document.querySelectorAll(selector)
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = text
  }

  // The ticket API sleeps when nobody has used it for a while and can take
  // most of a minute to wake. Give up quietly rather than make a visitor
  // wait: the written-in numbers are already on the screen.
  var controller = typeof AbortController === 'function' ? new AbortController() : null
  var giveUp = setTimeout(function () {
    if (controller) controller.abort()
  }, 6000)

  if (typeof fetch !== 'function') return

  fetch(TICKETS + '/api/event', {
    signal: controller ? controller.signal : undefined,
    mode: 'cors',
  })
    .then(function (response) {
      return response.ok ? response.json() : Promise.reject(new Error('bad status'))
    })
    .then(function (event) {
      clearTimeout(giveUp)
      if (!event || !event.tiers) return

      put('[data-live="price"]', money(event.price))

      event.tiers.forEach(function (tier) {
        put('[data-tier-price="' + tier.code + '"]', money(tier.price))
        // The crossed-out price. Hide it when there is no saving to show.
        var mrp = document.querySelectorAll('[data-tier-mrp="' + tier.code + '"]')
        for (var i = 0; i < mrp.length; i++) {
          if (tier.mrp && tier.mrp > tier.price) {
            mrp[i].textContent = money(tier.mrp)
            mrp[i].hidden = false
          } else {
            mrp[i].hidden = true
          }
        }
        // How many are left is never shown. Only the fact that a type has run
        // out, because somebody about to click "Book Gold" has to know.
        var state = document.querySelectorAll('[data-tier-state="' + tier.code + '"]')
        for (var j = 0; j < state.length; j++) state[j].hidden = !tier.sold_out
      })

      if (event.sold_out) {
        put('.sticky-cta', 'Sold out')
      }
    })
    .catch(function () {
      clearTimeout(giveUp)
      /* The numbers written into the page stay. Nothing to tell the visitor. */
    })
})()

// ---------- countdown ----------
// Counts down to a real deadline, not a window that restarts on every load.
// Change COUNTDOWN_TARGET to move it. Kept in its own block so it still runs
// when fetch is missing.
;(function () {
  'use strict'

  // Booking closes at the end of 24 December 2026, IST. The concert is on
  // 25 December 2026.
  var COUNTDOWN_TARGET = '2026-12-24T23:59:59+05:30'

  var box = document.getElementById('countdown')
  if (!box) return

  var days = box.querySelector('[data-cd="days"]')
  var hours = box.querySelector('[data-cd="hours"]')
  var minutes = box.querySelector('[data-cd="minutes"]')
  var seconds = box.querySelector('[data-cd="seconds"]')
  var label = box.querySelector('.countdown__label')

  var endsAt = new Date(COUNTDOWN_TARGET).getTime()
  var timer = null

  function pad(n) {
    return n < 10 ? '0' + n : String(n)
  }

  function tick() {
    // Never show a negative clock if the visitor's device clock is behind.
    var left = Math.max(0, endsAt - Date.now())
    if (left === 0) {
      stop()
      box.classList.add('is-done')
      if (label) label.textContent = 'Booking closed'
    }
    var total = Math.floor(left / 1000)
    days.textContent = pad(Math.floor(total / 86400))
    hours.textContent = pad(Math.floor(total / 3600) % 24)
    minutes.textContent = pad(Math.floor(total / 60) % 60)
    seconds.textContent = pad(total % 60)
  }

  function stop() {
    if (timer) {
      clearInterval(timer)
      timer = null
    }
  }

  tick()
  // Already past the deadline: tick() has set the ended state, so no timer.
  if (endsAt > Date.now()) timer = setInterval(tick, 1000)
  // No unmount on a plain page: leaving the page is the closest thing.
  window.addEventListener('pagehide', stop)
})()
