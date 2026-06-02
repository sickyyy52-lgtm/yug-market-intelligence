import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AuthShell } from '@/components/layout/AuthShell'
import { Reveal } from '@/components/ui/Motion'
import { completeAuthenticatedEntry } from '@/lib/auth-session'
import { TextField } from '@/components/ui/TextField'
import { authApi, isTokenPair } from '@/lib/api'
import { useYugStore } from '@/store'

function passwordIssues(pw: string): string[] {
  const issues: string[] = []
  if (pw.length < 8) issues.push('At least 8 characters')
  if (pw.toLowerCase() === pw) issues.push('One uppercase letter')
  if (pw.toUpperCase() === pw) issues.push('One lowercase letter')
  if (!/\d/.test(pw)) issues.push('One digit')
  return issues
}

function getSignupErrorMessage(payload: unknown): string {
  if (!payload) return 'Could not create account. Try again.'
  if (typeof payload === 'string') return payload
  if (typeof payload === 'object') {
    const candidate = payload as { detail?: unknown; message?: unknown }
    if (typeof candidate.detail === 'string' && candidate.detail.trim()) {
      return candidate.detail
    }
    if (typeof candidate.message === 'string' && candidate.message.trim()) {
      return candidate.message
    }
  }
  return 'Could not create account. Try again.'
}

export function Signup() {
  const navigate = useNavigate()
  const beginAuthRequest = useYugStore((state) => state.beginAuthRequest)
  const failAuthRequest = useYugStore((state) => state.failAuthRequest)
  const resetAuthRequest = useYugStore((state) => state.resetAuthRequest)

  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [phone, setPhone] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const submitLockRef = useRef(false)

  const issues = useMemo(() => passwordIssues(password), [password])
  const passwordOk = password.length > 0 && issues.length === 0

  async function handleSignup(e: React.FormEvent) {
    e.preventDefault()
    if (submitLockRef.current || !email.trim() || !passwordOk) return

    if (!beginAuthRequest()) return

    const normalizedEmail = email.trim().toLowerCase()
    submitLockRef.current = true
    setLoading(true)
    setError(null)
    setNotice('Creating your secure session…')

    try {
      const signupResponse = await authApi.signup({
        full_name: fullName.trim() || undefined,
        email: normalizedEmail,
        phone_number: phone.trim() || undefined,
        password,
      })

      if (!isTokenPair(signupResponse.data)) {
        const message = getSignupErrorMessage(signupResponse.data)
        failAuthRequest(message)
        setError(message)
        setNotice(null)
        return
      }

      setError(null)
      setNotice('Opening your workspace…')
      await completeAuthenticatedEntry(signupResponse.data, normalizedEmail)
      navigate('/dashboard', { replace: true })
    } catch (err: unknown) {
      const e = err as { response?: { status?: number; data?: unknown } }
      if (e?.response?.status === 429) {
        resetAuthRequest()
        setError(null)
        setNotice('Creating your secure session… Please wait a moment and try again.')
        return
      }
      const message = getSignupErrorMessage(e?.response?.data)
      failAuthRequest(message)
      setError(message)
      setNotice(null)
    } finally {
      submitLockRef.current = false
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title="Create Account"
      subtitle="Set up your YUG workspace with your existing backend account flow."
      footer={(
        <div className="text-sm text-text-secondary">
          Already have an account?{' '}
          <Link to="/login" className="text-brand hover:text-brand">
            Sign In
          </Link>
        </div>
      )}
    >
      <form onSubmit={handleSignup} className="space-y-4">
        <Reveal delay={20}>
          <TextField
            label="Full Name"
            type="text"
            autoComplete="name"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
            placeholder="Your full name"
          />
        </Reveal>

        <Reveal delay={50}>
          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            required
            autoFocus
          />
        </Reveal>

        <Reveal delay={80}>
          <TextField
            label="Phone Number"
            type="tel"
            autoComplete="tel"
            inputMode="tel"
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
            placeholder="+91 98765 43210"
          />
        </Reveal>

        <Reveal delay={110}>
          <TextField
            label="Password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Create a password"
            required
            minLength={8}
          />
        </Reveal>

        {password.length > 0 && issues.length > 0 ? (
          <div className="rounded-md border border-panel-border bg-panel-muted px-4 py-3">
            <ul className="space-y-1 text-sm text-text-secondary">
              {issues.map((issue) => (
                <li key={issue}>• {issue}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {loading || notice ? (
          <div className="rounded-md border border-panel-border bg-panel-muted px-4 py-3 text-sm text-text-secondary">
            {notice ?? 'Creating your secure session…'}
          </div>
        ) : null}

        {error ? (
          <div className="rounded-md border border-bearish/20 bg-bearish-bg px-4 py-3 text-sm text-bearish-text">
            {error}
          </div>
        ) : null}

        <button
          type="submit"
          disabled={loading || !email.trim() || !passwordOk}
          className="btn-primary w-full"
        >
          {loading ? 'Creating session…' : 'Create Account'}
        </button>
      </form>
    </AuthShell>
  )
}
