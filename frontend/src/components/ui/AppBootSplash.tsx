import { useEffect, useState, useSyncExternalStore } from 'react'
import { cn } from '@/lib/cn'
import {
  getAppSplashSnapshot,
  subscribeAppSplash,
  triggerBootSplashOnce,
} from '@/lib/app-splash'

const BOOT_SPLASH_TOTAL_MS = 2400
const FADE_OUT_MS = 420

export function AppBootSplash() {
  const splash = useSyncExternalStore(subscribeAppSplash, getAppSplashSnapshot)
  const [visible, setVisible] = useState(false)
  const [mounted, setMounted] = useState(false)

  useEffect(() => {
    triggerBootSplashOnce(BOOT_SPLASH_TOTAL_MS)
  }, [])

  useEffect(() => {
    if (!splash.active) {
      setMounted(false)
      setVisible(false)
      return
    }

    setMounted(true)
    setVisible(true)

    const fadeStart = Math.max(splash.durationMs - FADE_OUT_MS, 0)
    const fadeTimer = window.setTimeout(() => {
      setVisible(false)
    }, fadeStart)

    return () => window.clearTimeout(fadeTimer)
  }, [splash.active, splash.cycle, splash.durationMs])

  if (!mounted || !splash.active) return null

  return (
    <div
      className={cn(
        'fixed inset-0 z-40 flex items-center justify-center bg-canvas transition-opacity duration-500 ease-out',
        visible ? 'opacity-100' : 'opacity-0',
      )}
      style={{ transitionDuration: `${Math.min(FADE_OUT_MS, splash.durationMs)}ms` }}
      aria-hidden="true"
    >
      <div className="text-center motion-reveal">
        <h1 className="text-3xl font-semibold tracking-[0.32em] text-ink sm:text-4xl">
          YUG
        </h1>
        <p className="mt-4 text-sm text-text-secondary sm:text-base">
          Market Intelligence
        </p>
      </div>
    </div>
  )
}
