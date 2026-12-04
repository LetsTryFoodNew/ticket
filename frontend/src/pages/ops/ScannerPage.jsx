import { useCallback, useEffect, useRef, useState } from 'react'
import { Html5Qrcode } from 'html5-qrcode'
import { api } from '../../api.js'
import ErrorBox from '../../components/ErrorBox.jsx'
import Layout from '../../components/Layout.jsx'
import Spinner from '../../components/Spinner.jsx'
import { clockTime } from '../../format.js'

const REGION_ID = 'qr-reader'
const SAME_QR_GAP_MS = 3000   // the camera reads one QR many times
const AUTO_RESET_MS = 4000

const LOOK = {
  VALID: { className: 'scan-result--valid', icon: '✓', title: 'VALID' },
  ALREADY_USED: { className: 'scan-result--used', icon: '✕', title: 'ALREADY USED' },
  FAKE: { className: 'scan-result--fake', icon: '✕', title: 'FAKE TICKET' },
  CANCELLED: { className: 'scan-result--cancelled', icon: '!', title: 'CANCELLED' },
}

export default function ScannerPage() {
  const [result, setResult] = useState(null)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState(null)
  const [cameraError, setCameraError] = useState(null)
  const [seatsIn, setSeatsIn] = useState(0)
  const [typed, setTyped] = useState('')

  const scannerRef = useRef(null)
  const lastScan = useRef({ text: '', at: 0 })
  const busyRef = useRef(false)

  /** Ask the server about one QR text. */
  const check = useCallback(async (qrText) => {
    if (busyRef.current) return
    busyRef.current = true
    setChecking(true)
    setError(null)
    try {
      const answer = await api.scan(qrText)
      setResult(answer)
      if (answer.result === 'VALID') {
        setSeatsIn((count) => count + (answer.seats || 0))
        navigator.vibrate?.(120)
      } else {
        navigator.vibrate?.([80, 60, 80])
      }
    } catch (err) {
      setError(err)
    } finally {
      setChecking(false)
      busyRef.current = false
    }
  }, [])

  /** Called by the camera for every QR it reads. */
  const onCameraRead = useCallback(
    (text) => {
      const now = Date.now()
      if (text === lastScan.current.text && now - lastScan.current.at < SAME_QR_GAP_MS) return
      lastScan.current = { text, at: now }

      // Pause the camera so it does not keep reading while we ask the server.
      try {
        scannerRef.current?.pause(true)
      } catch {
        /* the camera may already be stopping */
      }
      check(text)
    },
    [check]
  )

  // Start the camera once. In React StrictMode this effect runs twice in dev,
  // so the cleanup must really stop and clear the camera, or two video
  // streams fight over the device.
  useEffect(() => {
    const scanner = new Html5Qrcode(REGION_ID, { verbose: false })
    scannerRef.current = scanner

    const started = scanner
      .start(
        { facingMode: 'environment' },          // back camera on a phone
        { fps: 10, qrbox: { width: 250, height: 250 } },
        onCameraRead,
        () => {}                                 // ignore "no QR in this frame"
      )
      .catch((err) => {
        setCameraError(
          err?.message?.includes('Permission')
            ? 'The camera is blocked. Allow the camera, or type the ticket text below.'
            : 'No camera here. You can type or paste the ticket text below.'
        )
      })

    return () => {
      // Wait for start() to finish before stopping, or the library throws.
      Promise.resolve(started)
        .then(() => scanner.stop())
        .catch(() => {})
        .finally(() => {
          try {
            scanner.clear()
          } catch {
            /* already cleared */
          }
          scannerRef.current = null
        })
    }
  }, [onCameraRead])

  /** Close the result screen and let the camera read again. */
  const scanNext = useCallback(() => {
    setResult(null)
    setError(null)
    try {
      scannerRef.current?.resume()
    } catch {
      /* the camera may not be running (typed input) */
    }
  }, [])

  // The result screen closes itself after 4 seconds.
  useEffect(() => {
    if (!result) return undefined
    const timer = setTimeout(scanNext, AUTO_RESET_MS)
    return () => clearTimeout(timer)
  }, [result, scanNext])

  function checkTyped(formEvent) {
    formEvent.preventDefault()
    if (!typed.trim()) return
    check(typed.trim())
    setTyped('')
  }

  const look = result ? LOOK[result.result] || LOOK.FAKE : null

  return (
    <Layout wide ops>
      <div className="scanner-shell">
        <div className="row row--between" style={{ marginBottom: 10 }}>
          <h1 style={{ margin: 0 }}>Scan tickets</h1>
          <span className="badge badge--green">
            Checked in: {seatsIn} seat{seatsIn === 1 ? '' : 's'}
          </span>
        </div>

        <ErrorBox error={error} />
        {cameraError && <div className="notice notice--warn" style={{ marginBottom: 12 }}>{cameraError}</div>}

        <div id={REGION_ID} />

        {checking && (
          <div className="loading-block">
            <Spinner dark /> Checking…
          </div>
        )}

        <p className="muted center" style={{ marginTop: 12 }}>
          Point the camera at the QR code on the ticket.
        </p>

        <div className="card" style={{ marginTop: 16 }}>
          <h2>No camera? Type the ticket text</h2>
          <form onSubmit={checkTyped}>
            <div className="field">
              <label htmlFor="typed-qr">Ticket text</label>
              <input
                id="typed-qr"
                className="mono"
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                placeholder="TKT-XXXX-XXXX.xxxxxxxxxxxxxxxx"
              />
            </div>
            <button type="submit" className="btn--block" disabled={checking}>
              {checking && <Spinner />} Check
            </button>
          </form>
        </div>
      </div>

      {result && look && (
        <div className={`scan-result ${look.className}`} role="alert">
          <div className="scan-result__icon">{look.icon}</div>
          <h2 className="scan-result__title">{look.title}</h2>

          {result.result === 'VALID' && (
            <>
              <div className="scan-result__name">{result.name}</div>
              {result.tier_name && (
                <div className="scan-result__tier">{result.tier_name.toUpperCase()}</div>
              )}
              <div className="scan-result__seats">
                {result.seats} seat{result.seats === 1 ? '' : 's'}
              </div>
              {result.food_coupon > 0 && (
                <p style={{ fontSize: 20, margin: '4px 0' }}>
                  Food coupon: ₹{result.food_coupon.toLocaleString('en-IN')}
                </p>
              )}
              <p>Let them in.</p>
            </>
          )}

          {result.result === 'ALREADY_USED' && (
            <>
              <p style={{ fontSize: 20 }}>
                Used at {clockTime(result.used_at)} by {result.scanned_by}
              </p>
              <p>Do not allow.</p>
            </>
          )}

          {result.result === 'FAKE' && <p style={{ fontSize: 20 }}>Do not allow.</p>}
          {result.result === 'CANCELLED' && (
            <p style={{ fontSize: 20 }}>This ticket was cancelled. Do not allow.</p>
          )}

          {result.ticket_id && <p className="mono">{result.ticket_id}</p>}

          <button type="button" onClick={scanNext} style={{ marginTop: 10, minWidth: 180 }}>
            Scan next
          </button>
        </div>
      )}
    </Layout>
  )
}
