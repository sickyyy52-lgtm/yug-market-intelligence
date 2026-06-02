type SplashMode = 'boot' | 'auth'

export interface AppSplashSnapshot {
  active: boolean
  cycle: number
  mode: SplashMode | null
  durationMs: number
}

const listeners = new Set<() => void>()

let snapshot: AppSplashSnapshot = {
  active: false,
  cycle: 0,
  mode: null,
  durationMs: 0,
}

let activeTimer: number | null = null
let bootShown = false

function emit() {
  listeners.forEach((listener) => listener())
}

function setSnapshot(next: AppSplashSnapshot) {
  snapshot = next
  emit()
}

function clearActiveTimer() {
  if (activeTimer !== null) {
    window.clearTimeout(activeTimer)
    activeTimer = null
  }
}

export function subscribeAppSplash(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function getAppSplashSnapshot() {
  return snapshot
}

export function triggerAppSplash(mode: SplashMode, durationMs: number) {
  clearActiveTimer()

  const nextCycle = snapshot.cycle + 1
  setSnapshot({
    active: true,
    cycle: nextCycle,
    mode,
    durationMs,
  })

  return new Promise<void>((resolve) => {
    activeTimer = window.setTimeout(() => {
      activeTimer = null
      setSnapshot({
        active: false,
        cycle: nextCycle,
        mode: null,
        durationMs: 0,
      })
      resolve()
    }, durationMs)
  })
}

export function triggerBootSplashOnce(durationMs: number) {
  if (bootShown) return
  bootShown = true
  void triggerAppSplash('boot', durationMs)
}
