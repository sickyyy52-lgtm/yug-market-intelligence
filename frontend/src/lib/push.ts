/**
 * Web Push subscription utilities.
 *
 * Flow:
 *   1. Fetch VAPID public key from backend
 *   2. Request notification permission from the browser
 *   3. Subscribe via PushManager with the VAPID key
 *   4. POST the PushSubscription to the backend
 *
 * Only called from the Onboarding notification consent step and
 * from the Settings screen (future).
 */

import { getStoredToken } from './api'

const VAPID_KEY_ENDPOINT = '/api/v1/push/vapid-public-key'
const SUBSCRIBE_ENDPOINT = '/api/v1/push/subscribe'
const UNSUBSCRIBE_ENDPOINT = '/api/v1/push/subscribe'

// ── Helpers ───────────────────────────────────────────────────────────────────

function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = window.atob(base64)
  return Uint8Array.from([...raw].map(c => c.charCodeAt(0)))
}

async function fetchVapidPublicKey(): Promise<string> {
  const res = await fetch(VAPID_KEY_ENDPOINT)
  if (!res.ok) throw new Error('Failed to fetch VAPID public key')
  const { public_key } = await res.json() as { public_key: string }
  return public_key
}

function authHeaders(): Record<string, string> {
  const token = getStoredToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

// ── Public API ────────────────────────────────────────────────────────────────

export type PushPermission = 'granted' | 'denied' | 'default'

export async function getPushPermission(): Promise<PushPermission> {
  if (!('Notification' in window)) return 'denied'
  return Notification.permission as PushPermission
}

export async function requestPushPermission(): Promise<PushPermission> {
  if (!('Notification' in window)) return 'denied'
  const result = await Notification.requestPermission()
  return result as PushPermission
}

export async function subscribeToPush(): Promise<boolean> {
  try {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return false

    const registration = await navigator.serviceWorker.ready

    const vapidPublicKey = await fetchVapidPublicKey()
    const applicationServerKey = urlBase64ToUint8Array(vapidPublicKey) as unknown as ArrayBuffer

    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey,
    })

    const subJson = subscription.toJSON()
    const body = {
      endpoint: subJson.endpoint!,
      keys: {
        p256dh: subJson.keys?.p256dh ?? '',
        auth: subJson.keys?.auth ?? '',
      },
    }

    const res = await fetch(SUBSCRIBE_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(body),
    })

    return res.status === 201
  } catch (err) {
    console.warn('[Yug push] subscribe failed:', err)
    return false
  }
}

export async function unsubscribeFromPush(): Promise<boolean> {
  try {
    if (!('serviceWorker' in navigator)) return false

    const registration = await navigator.serviceWorker.ready
    const subscription = await registration.pushManager.getSubscription()
    if (!subscription) return true

    const endpoint = subscription.endpoint
    await subscription.unsubscribe()

    const res = await fetch(UNSUBSCRIBE_ENDPOINT, {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ endpoint }),
    })

    return res.ok
  } catch (err) {
    console.warn('[Yug push] unsubscribe failed:', err)
    return false
  }
}

/** Check whether this browser has an active push subscription. */
export async function hasPushSubscription(): Promise<boolean> {
  try {
    if (!('serviceWorker' in navigator)) return false
    const registration = await navigator.serviceWorker.ready
    const sub = await registration.pushManager.getSubscription()
    return sub !== null
  } catch {
    return false
  }
}
