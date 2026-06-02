import { useEffect, useState } from 'react'
import { SurfaceCard } from '@/components/ui/SurfaceCard'
import { adminApi, type DhanTokenStatus } from '@/lib/api'

type Phase = 'loading' | 'idle' | 'rotating' | 'success' | 'error'

function formatTtl(sec: number): string {
  if (sec <= 0) return 'expired'
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (h >= 1) return `${h}h ${m}m`
  return `${m}m`
}

function formatSetAt(ts: number | null): string {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false })
}

function statusColor(status: DhanTokenStatus | null): string {
  if (!status) return 'text-text-secondary'
  if (status.source === 'missing') return 'text-bearish'
  if (status.ttl_remaining_sec < 4 * 3600) return 'text-warning'
  if (status.source === 'env_bootstrap') return 'text-warning'
  return 'text-bullish'
}

export function AdminRotateToken() {
  const [status, setStatus] = useState<DhanTokenStatus | null>(null)
  const [phase, setPhase] = useState<Phase>('loading')
  const [token, setToken] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  async function refresh() {
    try {
      const nextStatus = await adminApi.getDhanTokenStatus()
      setStatus(nextStatus)
      setPhase('idle')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not load status')
      setPhase('error')
    }
  }

  useEffect(() => {
    refresh()
    const tick = setInterval(refresh, 30_000)
    return () => clearInterval(tick)
  }, [])

  async function handleRotate() {
    if (token.trim().length < 20) {
      setErrorMsg('Token looks too short')
      setPhase('error')
      return
    }

    setPhase('rotating')
    setErrorMsg('')

    try {
      const result = await adminApi.rotateDhanToken(token.trim())
      setStatus(result.status)
      setToken('')
      setPhase('success')
      setTimeout(() => setPhase('idle'), 4000)
    } catch (err) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
        (err instanceof Error ? err.message : 'Rotation failed')
      setErrorMsg(detail)
      setPhase('error')
    }
  }

  return (
    <div className="mx-auto max-w-3xl px-1 py-2">
      <SurfaceCard className="p-6 sm:p-8">
        <h1 className="text-2xl font-semibold text-ink">Rotate Dhan Token</h1>
        <p className="mt-2 text-sm leading-6 text-text-secondary">
          Admin only · Dhan access tokens expire every 24 hours.
        </p>

        <SurfaceCard muted className="mt-8 p-5">
          <div className="mb-3 flex items-baseline justify-between">
            <span className="text-xs font-semibold uppercase tracking-[0.22em] text-text-secondary">
              Current token
            </span>
            <span className={`text-xs font-semibold uppercase tracking-[0.18em] ${statusColor(status)}`}>
              {status?.source ?? '—'}
            </span>
          </div>

          {phase === 'loading' ? (
            <p className="text-base text-text-secondary">Loading…</p>
          ) : null}

          {status ? (
            <>
              <p className="text-2xl font-semibold text-ink">
                {status.ttl_remaining_sec > 0
                  ? `Expires in ${formatTtl(status.ttl_remaining_sec)}`
                  : status.env_fallback_available
                    ? 'Using env bootstrap'
                    : 'Missing — feed unavailable'}
              </p>
              <p className="mt-2 text-sm text-text-secondary">
                Set at: {formatSetAt(status.set_at_ts)}
              </p>
              {status.set_by ? (
                <p className="mt-1 text-sm text-text-secondary">
                  Rotated by: {status.set_by}
                </p>
              ) : null}
            </>
          ) : null}
        </SurfaceCard>

        <div className="mt-8">
          <label className="mb-2 block text-xs font-semibold uppercase tracking-[0.22em] text-text-secondary">
            New access token
          </label>
          <div className="field-shell">
            <textarea
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Paste fresh Dhan JWT here"
              autoComplete="off"
              spellCheck={false}
              className="h-36 w-full resize-none rounded-2xl bg-transparent px-4 py-3 font-mono text-sm text-ink outline-none placeholder:text-text-secondary/55"
            />
          </div>
        </div>

        <button
          onClick={handleRotate}
          disabled={phase === 'rotating' || !token.trim()}
          className="btn-primary mt-5 w-full"
        >
          {phase === 'rotating' ? 'Rotating…' : 'Rotate Now'}
        </button>

        {phase === 'success' ? (
          <p className="mt-4 text-center text-sm text-bullish">
            ✓ Token rotated · feed reconnecting
          </p>
        ) : null}
        {phase === 'error' && errorMsg ? (
          <p className="mt-4 text-center text-sm text-bearish">
            {errorMsg}
          </p>
        ) : null}

        <p className="mt-8 text-sm leading-6 text-text-secondary">
          Generate a fresh token at{' '}
          <a
            href="https://web.dhan.co/access-token"
            target="_blank"
            rel="noopener noreferrer"
            className="font-semibold text-brand hover:text-brand-secondary"
          >
            web.dhan.co/access-token
          </a>{' '}
          and paste it here. The feed reconnects within a few seconds.
        </p>
      </SurfaceCard>
    </div>
  )
}
