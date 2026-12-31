import { onBeforeUnmount, onMounted, shallowRef } from 'vue'
import { pilot, pressRequest, statusCode } from './newsletter'
import type { Layout } from './readerLayout'
import type { Preferences } from './newsletter'
import type { Plan, Offer, Prices } from './checkout'

export interface Reader extends Preferences {
  plan?: Offer
  sample_claimed?: boolean
  sample_queued?: boolean
  email: string
  status: 'pending' | 'active' | 'paused' | 'unsubscribed'
  paused_until: string | null
  confirmed_at: string | null
  last_issue: string | null
  received: number
  submitted: number
  suppressed: boolean
  billing_enabled?: boolean
  billing_only?: boolean
}

export interface Membership {
  tier: 'free' | 'pro'
  status:
    | 'free'
    | 'trialing'
    | 'active'
    | 'past_due'
    | 'canceled'
    | 'incomplete'
    | 'unpaid'
    | 'paused'
    | 'incomplete_expired'
  plan: Plan | null
  period_end: string | null
  cancel_at_period_end: boolean
  prices: Prices
  pending: Plan | null
}

interface SessionTimes {
  server_time: string
  last_active_at: string
  expires_at: string
  absolute_expires_at: string
}

export interface Account extends SessionTimes {
  reader_key: string
  signed_in_at: string
  authenticated: true
  account_id: string
  email: string
  full_email?: string
  mail_status: 'pending' | 'active' | 'paused' | 'unsubscribed'
  suppressed: boolean
  sample_claimed: boolean
  billing_enabled: boolean
  membership: Membership | null
  reader?: Reader
  layout: Layout | null
}

type Session = Account | { authenticated: false }
export const viewer = shallowRef<Account>()
export const accountReady = shallowRef(false)
// Only the current tab can resume its login after the dialog is dismissed.
export const pendingLogin = shallowRef<{
  id: string
  address: string
  failures: number
  sentAt: number
}>()
// In-memory only. A masked address is for display, never for matching a draft.
export const recovery = shallowRef<{ readerKey: string; email: string }>()
let recoveringSession: string | undefined
let version = 0
let channel: BroadcastChannel | undefined

let expirationCheck: number | undefined
let nextActivity = 0
const minute = 60_000
const activityInterval = 5 * minute

function scheduleSession(times: SessionTimes) {
  window.clearTimeout(expirationCheck)
  // Work from server intervals even on devices with an inaccurate clock.
  const now = Date.parse(times.server_time)
  const remaining = Date.parse(times.expires_at) - now
  const inactive = now - Date.parse(times.last_active_at)
  if (!Number.isFinite(remaining) || !Number.isFinite(inactive)) return
  nextActivity = Date.now() + Math.max(0, activityInterval - inactive)
  expirationCheck = window.setTimeout(
    () => void refreshSession(),
    Math.min(2_000_000_000, Math.max(1000, remaining + 250)),
  )
}

export function cancelRecovery() {
  pendingLogin.value = undefined
  recovery.value = undefined
  recoveringSession = undefined
}

export function requestRecovery() {
  const previous = viewer.value
  if (!previous) return
  version++
  window.clearTimeout(expirationCheck)
  recoveringSession = previous.account_id
  recovery.value = { readerKey: previous.reader_key, email: previous.email }
  viewer.value = undefined
  accountReady.value = true
}

// A previous activity response must not overwrite a new sign-in or sign-out.
// Serialize only the four operations that can set a cookie.
let cookieWrite: Promise<unknown> = Promise.resolve()
function withCookieLock<T>(send: () => Promise<T>) {
  if (navigator.locks) return navigator.locks.request('hotday-reader-cookie', send)
  const pending = cookieWrite.then(send, send)
  cookieWrite = pending
  return pending
}

export async function accountRequest<T>(path: string, body?: object, owner?: string): Promise<T> {
  const send = () => pressRequest<T>('auth/' + path, body, owner)
  try {
    return await (['verify', 'activity', 'logout', 'logout-all'].includes(path)
      ? withCookieLock(send)
      : send())
  } catch (error) {
    if (owner && statusCode(error) === 401 && viewer.value?.account_id === owner) {
      if (path === 'logout' || path === 'logout-all') setSession({ authenticated: false })
      else requestRecovery()
      void refreshSession()
    }
    throw error
  }
}

export function setSession(next: Session, notify = true) {
  const previous = viewer.value?.account_id ?? recoveringSession
  version++
  window.clearTimeout(expirationCheck)
  // Set the new owner before clearing recovery, so only matching pending
  // preferences can be resumed by the layout watcher.
  viewer.value = next.authenticated ? next : undefined
  if (next.authenticated) scheduleSession(next)
  if (next.authenticated || notify) cancelRecovery()
  accountReady.value = true
  if (notify) channel?.postMessage(next.authenticated ? 'refresh' : { loggedOut: previous })
}

export async function refreshSession() {
  const current = ++version
  const owner = viewer.value?.account_id
  try {
    const session = await accountRequest<Session>('session')
    if (current === version) {
      if (session.authenticated) setSession(session, false)
      else if (owner) requestRecovery()
      else accountReady.value = true
    } else if (
      owner &&
      viewer.value?.account_id === owner &&
      (!session.authenticated || session.account_id !== owner)
    ) {
      void refreshSession()
    }
  } catch {
    // Network failure alone is never evidence of logout.
    if (current === version) {
      accountReady.value = true
      if (viewer.value) {
        window.clearTimeout(expirationCheck)
        expirationCheck = window.setTimeout(() => void refreshSession(), minute)
      }
    }
  }
}

let touching = false
function activity(event: Event) {
  const current = viewer.value
  if (!current || !event.isTrusted || document.hidden || touching || Date.now() < nextActivity)
    return
  touching = true
  nextActivity = Date.now() + activityInterval
  void accountRequest<SessionTimes>('activity', {}, current.account_id)
    .then((times) => {
      if (viewer.value?.account_id !== current.account_id) return
      updateAccount(current.account_id, times)
      scheduleSession(times)
    })
    .catch(() => {
      if (viewer.value?.account_id === current.account_id) nextActivity = Date.now() + minute
    })
    .finally(() => {
      touching = false
    })
}

export async function enroll(account: Account, plan: Offer, en: boolean) {
  if (account.mail_status !== 'pending' && account.mail_status !== 'unsubscribed') return
  const next = await accountRequest<Account>(
    'enroll',
    { plan, lang: en ? 'en' : 'zh' },
    account.account_id,
  )
  if (viewer.value?.account_id === next.account_id)
    setSession({ ...next, layout: viewer.value.layout })
}
export function updateAccount(
  owner: string,
  fields: Partial<
    Pick<
      Account,
      'sample_claimed' | 'mail_status' | 'membership' | 'layout' | 'reader' | keyof SessionTimes
    >
  >,
) {
  if (viewer.value?.account_id === owner) {
    version++
    viewer.value = { ...viewer.value, ...fields }
  }
}

export function useReaderAccount() {
  const inputs = ['pointerdown', 'keydown', 'wheel', 'touchstart']
  const sync = () => {
    if (!document.hidden) void refreshSession()
  }
  const restore = (event: PageTransitionEvent) => {
    if (event.persisted) sync()
  }
  onMounted(() => {
    if (!pilot) return
    void refreshSession()
    try {
      channel = new BroadcastChannel('hotday-account')
      channel.onmessage = ({ data }) => {
        if (data?.loggedOut && data.loggedOut === (viewer.value?.account_id ?? recoveringSession)) {
          cancelRecovery()
          setSession({ authenticated: false }, false)
        } else void refreshSession()
      }
    } catch {
      /* Visibility and server checks still apply. */
    }
    for (const input of inputs)
      window.addEventListener(input, activity, { passive: true, capture: true })
    window.addEventListener('online', sync)
    window.addEventListener('pageshow', restore)
    document.addEventListener('visibilitychange', sync)
  })
  onBeforeUnmount(() => {
    window.clearTimeout(expirationCheck)
    for (const input of inputs) window.removeEventListener(input, activity, true)
    window.removeEventListener('online', sync)
    window.removeEventListener('pageshow', restore)
    document.removeEventListener('visibilitychange', sync)
    channel?.close()
    channel = undefined
  })
}
