import { ref } from 'vue'
import { accountRequest, type Membership } from './readerAccount'
import { pressRequest } from './newsletter'
import { useReaderText } from './readerText'

export type Plan = 'month' | 'year'
export type Offer = Plan | 'sample'
export type Prices = Record<Plan, number>
export const paidPlan = (plan?: Offer): plan is Plan => plan === 'month' || plan === 'year'
export const dollars = (amount: number) => '$' + (amount / 100).toFixed(2)

// Subscription deadlines follow the reader's time zone, like the device list.
export function billingDate(iso: string, en: boolean) {
  return new Intl.DateTimeFormat(en ? 'en-GB' : 'zh-CN', {
    year: 'numeric',
    month: en ? 'short' : 'long',
    day: 'numeric',
  }).format(new Date(iso))
}

export function billingPrice(plan: Plan, prices: Prices, en: boolean) {
  const amount = dollars(prices[plan])
  if (en) return `${amount}/${plan}`
  return (plan === 'month' ? '每月 ' : '每年 ') + amount
}

export function endingMembership(m: Membership | null | undefined, en: boolean) {
  if (m?.tier !== 'pro' || m.status !== 'active' || !m.cancel_at_period_end || !m.period_end) return
  const plans = en ? { month: 'Monthly', year: 'Annual' } : { month: '月付会员', year: '年付会员' }
  return {
    title: m.plan ? 'HotDay Pro · ' + plans[m.plan] : 'HotDay Pro',
    until: (en ? 'Membership valid until ' : '会员有效期至 ') + billingDate(m.period_end, en),
    note: en
      ? 'Auto-renewal is off. Your plan will switch to Free when this period ends.'
      : '已关闭自动续费，到期后将恢复为免费用户。',
  }
}

export function useOffers() {
  const { text } = useReaderText()
  const prices = ref<Prices>()
  const unavailable = ref(false)
  async function load() {
    unavailable.value = false
    try {
      const catalog = await pressRequest<{ prices: Prices; currency: string }>('billing/plans')
      if (
        catalog.currency !== 'usd' ||
        ![catalog.prices.month, catalog.prices.year].every((n) => Number.isSafeInteger(n) && n > 0)
      )
        throw new Error('Invalid plans')
      prices.value = catalog.prices
    } catch {
      unavailable.value = true
    }
  }
  function name(plan: Offer) {
    if (plan === 'sample') return text('免费样刊', 'Free sample')
    const amount = prices.value?.[plan]
    return (
      'HotDay Pro · ' +
      (plan === 'month' ? text('月付', 'Monthly') : text('年付', 'Annual')) +
      (amount ? ' ' + dollars(amount) : '')
    )
  }
  return { prices, unavailable, load, name }
}

// Keep the private link out of Stripe's URLs and out of persistent storage.
// A return marker is only a cue to check the server, never proof of payment.
const storageKey = 'hotday.checkout'
export function restoreCheckout() {
  const match = /^#live\/checkout\/(success|cancel)$/.exec(location.hash)
  if (!match) return
  let path = '#live/manage'
  let account = ''
  try {
    const saved = sessionStorage.getItem(storageKey)
    sessionStorage.removeItem(storageKey)
    if (saved) {
      const { token, expires, owner } = JSON.parse(saved)
      if (expires > Date.now() && typeof owner === 'string') account = owner
      if (expires > Date.now() && typeof token === 'string' && /^[\w-]{43}$/.test(token))
        path += '/' + token + '/' + match[1]
    }
  } catch {
    // Use email recovery if this browser has disabled tab storage.
  }
  history.replaceState(history.state, '', path)
  return { outcome: match[1], owner: account }
}

export async function openCheckout(
  token: string,
  plan: Plan,
  stillHere: () => boolean,
  owner: string | undefined,
  locale: 'zh' | 'en',
) {
  const { url } = owner
    ? await accountRequest<{ url: string }>('billing/checkout', { plan, locale }, owner)
    : await pressRequest<{ url: string }>('billing/checkout', { token, plan, locale })
  const checkout = new URL(url)
  if (checkout.origin !== 'https://checkout.stripe.com' || checkout.username || checkout.password)
    throw new Error('Unexpected checkout address')
  if (!stillHere()) return
  try {
    sessionStorage.setItem(
      storageKey,
      JSON.stringify({ ...(owner ? { owner } : { token }), expires: Date.now() + 3600000 }),
    )
  } catch {
    // The return page still offers email recovery.
  }
  location.assign(checkout.href)
}
