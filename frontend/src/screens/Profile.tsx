import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { SurfaceCard } from '@/components/ui/SurfaceCard'
import { TextField } from '@/components/ui/TextField'
import { authApi } from '@/lib/api'
import { formatMemberSince } from '@/lib/profile'
import { useYugStore } from '@/store'

type ProfileForm = {
  fullName: string
  email: string
  phone: string
  memberSince: string
}

function getProfileErrorMessage(payload: unknown): string {
  if (!payload) return 'Could not save your profile right now.'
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
  return 'Could not save your profile right now.'
}

export function Profile() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  const currentUser = useYugStore((state) => state.currentUser)
  const profileRevision = useYugStore((state) => state.profileRevision)
  const setCurrentUser = useYugStore((state) => state.setCurrentUser)
  const clearAuth = useYugStore((state) => state.clearAuth)
  const markProfileUpdated = useYugStore((state) => state.markProfileUpdated)

  const [form, setForm] = useState<ProfileForm>({
    fullName: '',
    email: '',
    phone: '',
    memberSince: '',
  })
  const [saved, setSaved] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)

  const remoteProfile = currentUser
  const isLoading = !!token && !authReady

  useEffect(() => {
    setSaved(null)
    setSaveError(null)
  }, [profileRevision, currentUser?.email])

  useEffect(() => {
    if (!remoteProfile) return
    setForm({
      fullName: remoteProfile.full_name,
      email: remoteProfile.email,
      phone: remoteProfile.phone_number ?? '',
      memberSince: remoteProfile.created_at,
    })
  }, [remoteProfile])

  const saveMutation = useMutation({
    mutationFn: (payload: { full_name: string; email: string; phone_number: string }) =>
      authApi.updateCurrentUser(payload),
    onSuccess: (updatedProfile) => {
      setCurrentUser(updatedProfile)
      setForm({
        fullName: updatedProfile.full_name,
        email: updatedProfile.email,
        phone: updatedProfile.phone_number ?? '',
        memberSince: updatedProfile.created_at,
      })
      setSaved('Changes saved.')
      setSaveError(null)
      markProfileUpdated()
      queryClient.invalidateQueries({ queryKey: ['brief'] })
      console.log('PROFILE SAVED', updatedProfile)
    },
  })

  const baselineProfile = useMemo(() => {
    if (remoteProfile) {
      return {
        fullName: remoteProfile.full_name,
        email: remoteProfile.email,
        phone: remoteProfile.phone_number ?? '',
      }
    }
    return {
      fullName: '',
      email: '',
      phone: '',
    }
  }, [remoteProfile])

  const hasRenderableProfile = Boolean(remoteProfile)

  const hasChanges = useMemo(() => (
    form.fullName.trim() !== baselineProfile.fullName
    || form.email.trim().toLowerCase() !== baselineProfile.email
    || form.phone.trim() !== baselineProfile.phone
  ), [baselineProfile, form])

  function updateField<K extends keyof ProfileForm>(field: K, value: ProfileForm[K]) {
    setSaved(null)
    setSaveError(null)
    setForm((current) => ({ ...current, [field]: value }))
  }

  async function handleSave(event: React.FormEvent) {
    event.preventDefault()
    const normalizedEmail = form.email.trim().toLowerCase() || currentUser?.email?.trim().toLowerCase() || ''
    const nextName = form.fullName.trim()
    if (!normalizedEmail) {
      setSaveError('Email is required.')
      return
    }
    if (!nextName) {
      setSaveError('Full name is required.')
      return
    }

    setSaved(null)
    setSaveError(null)

    try {
      await saveMutation.mutateAsync({
        full_name: nextName,
        email: normalizedEmail,
        phone_number: form.phone.trim(),
      })
    } catch (caughtError: unknown) {
      const responseError = caughtError as { response?: { data?: unknown } }
      setSaveError(getProfileErrorMessage(responseError?.response?.data))
      console.error('PROFILE SAVE FAILED', caughtError)
    }
  }

  function handleLogout() {
    queryClient.clear()
    clearAuth()
    navigate('/login', { replace: true })
  }

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <div>
        <h2 className="text-2xl font-semibold text-ink">Profile</h2>
        <p className="mt-1 text-sm text-text-secondary">
          Keep your YUG identity up to date.
        </p>
      </div>

      <SurfaceCard className="p-6 sm:p-8">
        {!authReady || (isLoading && !hasRenderableProfile) ? (
          <p className="mb-6 text-sm text-text-secondary">Loading your profile…</p>
        ) : null}

        {!isLoading && !remoteProfile && !hasRenderableProfile ? (
          <div className="mb-6 rounded-md border border-panel-border bg-panel-muted px-4 py-3 text-sm text-text-secondary">
            We couldn’t load your account details. Please sign in again.
          </div>
        ) : null}

        {saveError ? (
          <div className="mb-6 rounded-md border border-bearish/20 bg-bearish-bg px-4 py-3 text-sm text-bearish-text">
            {saveError}
          </div>
        ) : null}

        <form onSubmit={handleSave} className="space-y-6">
          <TextField
            label="Full Name"
            type="text"
            autoComplete="name"
            value={form.fullName}
            onChange={(event) => updateField('fullName', event.target.value)}
            placeholder="Your full name"
          />

          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            value={form.email}
            onChange={(event) => updateField('email', event.target.value)}
            placeholder="you@example.com"
            hint="Your sign-in email. Changes sync to your account immediately."
          />

          <TextField
            label="Phone Number"
            type="tel"
            autoComplete="tel"
            inputMode="tel"
            value={form.phone}
            onChange={(event) => updateField('phone', event.target.value)}
            placeholder="+91 98765 43210"
          />

          <div className="border-t border-panel-border pt-6">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.2em] text-text-secondary">
                  Member since
                </p>
                <p className="mt-2 text-sm text-ink">
                  {form.memberSince ? formatMemberSince(form.memberSince) : '—'}
                </p>
              </div>
              {saved ? (
                <span className="text-sm text-text-secondary">{saved}</span>
              ) : null}
            </div>
          </div>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <button
              type="button"
              onClick={handleLogout}
              className="btn-secondary"
            >
              Log Out
            </button>

            <button
              type="submit"
              disabled={!hasChanges || saveMutation.isPending}
              className="btn-primary sm:min-w-[160px]"
            >
              {saveMutation.isPending ? 'Saving…' : 'Save Changes'}
            </button>
          </div>
        </form>
      </SurfaceCard>
    </div>
  )
}
