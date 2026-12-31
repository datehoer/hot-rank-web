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

export interface Account {
  authenticated: true
  account_id: string
  email: string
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
let version = 0
let channel: BroadcastChannel | undefined

// Only an opaque tab/account match value travels in JS. The actual session
// remains in an HttpOnly cookie and is sent only to the account endpoints.
export async function accountRequest<T>(path: string, body?: object, owner?: string) {
  try {
    return await pressRequest<T>('auth/' + path, body, owner)
  } catch (error) {
    if (owner && statusCode(error) === 401 && viewer.value?.account_id === owner) {
      setSession({ authenticated: false }, false)
      void refreshSession()
    }
    throw error
  }
}

export function setSession(next: Session, notify = true) {
  version++
  if (next.authenticated) pendingLogin.value = undefined
  viewer.value = next.authenticated ? next : undefined
  accountReady.value = true
  if (notify) channel?.postMessage('refresh')
}
export async function refreshSession() {
  const current = ++version
  const owner = viewer.value?.account_id
  try {
    const session = await accountRequest<Session>('session')
    if (current === version) setSession(session, false)
    else if (
      owner &&
      viewer.value?.account_id === owner &&
      (!session.authenticated || session.account_id !== owner)
    ) {
      // Saving preferences can finish while a different tab is signing out.
      void refreshSession()
    }
  } catch {
    // A temporary network problem should not sign readers out.
    if (current === version) accountReady.value = true
  }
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
    Pick<Account, 'sample_claimed' | 'mail_status' | 'membership' | 'layout' | 'reader'>
  >,
) {
  if (viewer.value?.account_id === owner) {
    version++
    viewer.value = { ...viewer.value, ...fields }
  }
}

export function useReaderAccount() {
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
      channel.onmessage = () => void refreshSession()
    } catch {
      /* Visibility and server checks still apply. */
    }
    window.addEventListener('pageshow', restore)
    document.addEventListener('visibilitychange', sync)
  })
  onBeforeUnmount(() => {
    window.removeEventListener('pageshow', restore)
    document.removeEventListener('visibilitychange', sync)
    channel?.close()
    channel = undefined
  })
}
