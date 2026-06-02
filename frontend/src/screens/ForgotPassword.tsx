import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AuthShell } from '@/components/layout/AuthShell'
import { Reveal, SoftRise } from '@/components/ui/Motion'
import { completeAuthenticatedEntry } from '@/lib/auth-session'
import { TextField } from '@/components/ui/TextField'
import { authApi, isTokenPair } from '@/lib/api'
import { useYugStore } from '@/store'

type Step = 'email' | 'reset'

function passwordIssues(pw: string): string[] {
  const issues: string[] = []
  if (pw.length < 8) issues.push('At least 8 characters')
  if (pw.toLowerCase() === pw) issues.push('One uppercase letter')
  if (pw.toUpperCase() === pw) issues.push('One lowercase letter')
  if (!/\d/.test(pw)) issues.push('One digit')
  return issues
}

export function ForgotPassword() {
  const navigate = useNavigate()
  const beginAuthRequest = useYugStore((state) => state.beginAuthRequest)
  const failAuthRequest = useYugStore((state) => state.failAuthRequest)
  const resetAuthRequest = useYugStore((state) => state.resetAuthRequest)

  const [step, setStep] = useState<Step>('email')
  const [email, setEmail] = useState('')
  const [otp, setOtp] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const resetSubmitLockRef = useRef(false)

  const issues = passwordIssues(newPassword)
  const passwordOk = newPassword.length > 0 && issues.length === 0

  async function handleEmail(e: React.FormEvent) {
    e.preventDefault()
    if (!email.trim()) return

    setLoading(true)
    setError(null)
    try {
      await authApi.forgotPassword(email.trim().toLowerCase())
      setStep('reset')
    } catch (err: unknown) {
      const e = err as { response?: { status?: number } }
      if (e?.response?.status === 429) {
        setError('Too many requests. Try again in 15 minutes.')
      } else {
        setError('Could not send code. Try again.')
      }
    } finally {
      setLoading(false)
    }
  }

  async function handleReset(e: React.FormEvent) {
    e.preventDefault()
    if (resetSubmitLockRef.current || otp.length !== 6 || !passwordOk) return

    if (!beginAuthRequest()) return

    const normalizedEmail = email.trim().toLowerCase()
    resetSubmitLockRef.current = true
    setLoading(true)
    setError(null)

    try {
      const res = await authApi.resetPassword(normalizedEmail, otp, newPassword)
      if (!isTokenPair(res)) {
        failAuthRequest('We could not finish signing you in. Please try again.')
        return
      }
      await completeAuthenticatedEntry(res, normalizedEmail)
      navigate('/dashboard', { replace: true })
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } } }
      if (e?.response?.data?.detail?.toLowerCase().includes('too many')) {
        resetAuthRequest()
        setError('Please wait a moment and try again.')
        return
      }
      const message = e?.response?.data?.detail ?? 'Invalid or expired code.'
      failAuthRequest(message)
      setError(message)
      setOtp('')
    } finally {
      resetSubmitLockRef.current = false
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title={step === 'email' ? 'Reset Password' : 'Set a New Password'}
      subtitle={
        step === 'email'
          ? 'Request a secure reset code and get back into your market workspace.'
          : 'Enter the code from your inbox and choose a fresh password.'
      }
      footer={step === 'email' ? (
        <Link to="/login" className="text-sm font-semibold text-brand hover:text-brand-secondary">
          Back to Sign In
        </Link>
      ) : null}
    >
      {step === 'email' ? (
        <form onSubmit={handleEmail} className="space-y-5">
          <Reveal delay={30}>
            <TextField
              label="Email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              hint="If your email is registered, we’ll send a 6-digit reset code."
              required
              autoFocus
            />
          </Reveal>

          {error ? (
            <SoftRise className="rounded-2xl border border-bearish/20 bg-bearish-bg px-4 py-3 text-sm text-bearish-text">
              {error}
            </SoftRise>
          ) : null}

          <SoftRise delay={90}>
            <button
              type="submit"
              disabled={loading || !email.trim()}
              className="btn-primary w-full"
            >
              {loading ? 'Sending…' : 'Send Reset Code'}
            </button>
          </SoftRise>
        </form>
      ) : (
        <form onSubmit={handleReset} className="space-y-5">
          <SoftRise className="rounded-2xl border border-brand-secondary/10 bg-panel-muted/80 px-4 py-4 text-sm leading-6 text-text-secondary">
            Check <span className="font-semibold text-ink">{email}</span> for your 6-digit reset code.
          </SoftRise>

          <Reveal delay={40}>
            <TextField
              label="Reset Code"
              type="text"
              inputMode="numeric"
              pattern="\d{6}"
              maxLength={6}
              value={otp}
              onChange={(event) => setOtp(event.target.value.replace(/\D/g, ''))}
              placeholder="000000"
              autoFocus
              className="text-center font-mono text-xl tracking-[0.45em]"
            />
          </Reveal>

          <Reveal delay={80}>
            <TextField
              label="New Password"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              placeholder="Create a secure password"
              required
              minLength={8}
            />
          </Reveal>

          {newPassword.length > 0 && issues.length > 0 ? (
            <SoftRise className="rounded-2xl border border-panel-border/80 bg-panel-muted/75 px-4 py-3">
              <p className="text-xs font-semibold uppercase tracking-[0.2em] text-text-secondary">
                Password checklist
              </p>
              <ul className="mt-3 space-y-1.5">
                {issues.map((issue) => (
                  <li key={issue} className="text-sm text-text-secondary">
                    • {issue}
                  </li>
                ))}
              </ul>
            </SoftRise>
          ) : null}

          {error ? (
            <SoftRise className="rounded-2xl border border-bearish/20 bg-bearish-bg px-4 py-3 text-sm text-bearish-text">
              {error}
            </SoftRise>
          ) : null}

          <SoftRise delay={120}>
            <button
              type="submit"
              disabled={loading || otp.length !== 6 || !passwordOk}
              className="btn-primary w-full"
            >
              {loading ? 'Resetting…' : 'Reset Password & Sign In'}
            </button>
          </SoftRise>

          <button
            type="button"
            onClick={() => {
              setStep('email')
              setOtp('')
              setNewPassword('')
              setError(null)
            }}
            className="w-full text-center text-sm text-text-secondary hover:text-brand"
          >
            Use a different email
          </button>
        </form>
      )}
    </AuthShell>
  )
}
