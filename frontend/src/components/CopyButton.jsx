import { useEffect, useState } from 'react'

/** Copies text and says "Copied!" for two seconds. */
export default function CopyButton({ text, label = 'Copy', small = true }) {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return undefined
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // Older browsers and pages that are not https
      const box = document.createElement('textarea')
      box.value = text
      box.style.position = 'fixed'
      box.style.opacity = '0'
      document.body.appendChild(box)
      box.select()
      document.execCommand('copy')
      document.body.removeChild(box)
    }
    setCopied(true)
  }

  return (
    <button
      type="button"
      className={`btn--ghost${small ? ' btn--small' : ''}`}
      onClick={copy}
      aria-live="polite"
    >
      {copied ? 'Copied!' : label}
    </button>
  )
}
