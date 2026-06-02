import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Reveal } from '@/components/ui/Motion'
import { cn } from '@/lib/cn'
import { useYugStore } from '@/store'

export function Onboarding() {
  const navigate = useNavigate()
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  const [isExiting, setIsExiting] = useState(false)

  useEffect(() => {
    if (!authReady) return undefined

    const fadeTimer = window.setTimeout(() => {
      setIsExiting(true)
    }, 2200)

    const timer = window.setTimeout(() => {
      navigate(token ? '/dashboard' : '/login', { replace: true })
    }, 2900)

    return () => {
      window.clearTimeout(fadeTimer)
      window.clearTimeout(timer)
    }
  }, [authReady, navigate, token])

  return (
    <div
      className={cn(
        'flex min-h-dvh items-center justify-center bg-white px-4 transition-opacity duration-700 ease-out',
        isExiting ? 'opacity-0' : 'opacity-100',
      )}
    >
      <Reveal className="text-center" delay={120}>
        <h1 className="text-3xl font-semibold tracking-[0.32em] text-ink sm:text-4xl">
          YUG
        </h1>
        <p className="mt-4 text-sm text-text-secondary sm:text-base">
          Market Intelligence
        </p>
      </Reveal>
    </div>
  )
}
