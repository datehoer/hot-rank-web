import { onMounted, onBeforeUnmount, shallowRef } from 'vue'
import { useReaderText } from './readerText'

export const newsletterEnabled =
  !import.meta.env.SSR && document.documentElement.dataset.newsletter === 'on'
export const pilot = !import.meta.env.SSR && document.documentElement.dataset.pilot === 'on'
export const publicationPages = ['read', 'issue', 'archive'] as const
export type PublicationPage = (typeof publicationPages)[number]
export const subscriptionPages = [
  'subscribe',
  'confirm',
  'manage',
  'unsubscribe',
  'feedback',
] as const
export type SubscriptionPage = (typeof subscriptionPages)[number]

export type Slot = 'morning' | 'evening'
export interface Issue {
  id: number
  number: string
  date: string
  slot: Slot
  version: number
  published_at: string
  title: string
  summary: string
  minutes: number
  articles: number
  cover: string | null
  pdf: string
  items: {
    title: string
    section: string
    sentence: string
    sources: { name: string; url: string }[]
  }[]
}
export type Resource<T> =
  | { status: 'ready'; value: T }
  | { status: 'loading' }
  | { status: 'error'; code: number }

export interface MailChallenge {
  id: string
  question: string
}
export type MailLimit =
  | { detail: 'challenge_required'; challenge: MailChallenge }
  | {
      detail: 'too_many_requests' | 'mail_cooldown' | 'mail_budget_exhausted'
      retry_after: number
    }

async function mailLimit(response: Response): Promise<MailLimit | undefined> {
  // Nginx can also return a 429 without a JSON body.
  const data = await response.json().catch(() => null)
  if (data?.detail === 'challenge_required') {
    const challenge = data.challenge
    if (typeof challenge?.id === 'string' && typeof challenge?.question === 'string') {
      return { detail: data.detail, challenge }
    }
  } else if (
    ['too_many_requests', 'mail_cooldown', 'mail_budget_exhausted'].includes(data?.detail) &&
    Number.isSafeInteger(data.retry_after) &&
    data.retry_after > 0
  ) {
    return { detail: data.detail, retry_after: data.retry_after }
  }
}

export class PressError extends Error {
  constructor(
    readonly status: number,
    readonly limit?: MailLimit,
  ) {
    super('Could not complete the request.')
  }
}

export async function pressRequest<T>(path: string, body?: object, owner?: string): Promise<T> {
  const auth = path.startsWith('auth/')
  const response = await fetch('/api/press/' + path, {
    ...(body
      ? {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(auth && owner ? { 'X-HotDay-Account': owner } : {}),
          },
          body: JSON.stringify(body),
        }
      : { method: 'GET' }),
    keepalive: path === 'auth/layout',
    signal: AbortSignal.timeout(path.includes('billing/') ? 45000 : 15000),
    credentials: auth ? 'same-origin' : 'omit',
    referrerPolicy: 'origin',
    cache: 'no-store',
  })
  if (!response.ok) {
    const limit =
      response.status === 429 &&
      (path === 'auth/start' || path === 'subscribe' || path === 'request-management')
        ? await mailLimit(response)
        : undefined
    throw new PressError(response.status, limit)
  }
  return response.json()
}

export function statusCode(error: unknown) {
  return error instanceof PressError ? error.status : 0
}

export function useIssueText() {
  const { text, en } = useReaderText()
  function label(slot: Slot) {
    return slot === 'morning' ? text('早刊', 'Morning') : text('晚刊', 'Evening')
  }
  function date(iso: string, time = false) {
    return new Intl.DateTimeFormat(en.value ? 'en-GB' : 'zh-CN', {
      dateStyle: 'medium',
      timeStyle: time ? 'short' : undefined,
      timeZone: 'Asia/Shanghai',
    }).format(new Date(iso))
  }
  function stamp(issue: Issue) {
    return label(issue.slot) + ' ' + issue.number + '　·　' + date(issue.date)
  }
  function count(issue: Issue) {
    return text(
      issue.articles + ' 篇简报　·　约 ' + issue.minutes + ' 分钟',
      issue.articles + ' briefs · ' + issue.minutes + ' min read',
    )
  }
  return { label, date, stamp, count }
}

// Keep the open home page current without blanking the headline while checking.
export function useLatestIssue() {
  const latest = shallowRef<Resource<Issue>>({ status: 'loading' })
  let inFlight = false
  async function refreshIssue() {
    if (!newsletterEnabled || inFlight || document.hidden) return
    inFlight = true
    if (latest.value.status === 'error') latest.value = { status: 'loading' }
    try {
      latest.value = { status: 'ready', value: await pressRequest<Issue>('issues/latest') }
    } catch (err) {
      latest.value = { status: 'error', code: statusCode(err) }
    } finally {
      inFlight = false
    }
  }
  let timer: number | undefined
  if (newsletterEnabled) {
    onMounted(() => {
      void refreshIssue()
      timer = window.setInterval(refreshIssue, 60000)
      document.addEventListener('visibilitychange', refreshIssue)
      window.addEventListener('focus', refreshIssue)
    })
    onBeforeUnmount(() => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refreshIssue)
      window.removeEventListener('focus', refreshIssue)
    })
  }
  return { latest, refreshIssue }
}

export interface Preferences {
  slot: Slot | 'both'
  format: 'light' | 'full' | 'brief'
  weekdays: boolean
}

export function usePreferenceText() {
  const { text } = useReaderText()
  const { label } = useIssueText()
  function delivery(slot: Preferences['slot']) {
    return slot === 'both' ? text('早晚刊', 'Both') : label(slot)
  }
  function format(value: Preferences['format']) {
    return {
      light: text('轻量版', 'Light'),
      full: text('完整版', 'Full'),
      brief: text('简报版', 'Brief'),
    }[value]
  }
  function description(prefs: Preferences) {
    const days = prefs.weekdays ? text('仅工作日', 'Weekdays only') : text('每天', 'Every day')
    return [delivery(prefs.slot), format(prefs.format), days].join(' · ')
  }
  return { delivery, format, description }
}

// One in-flight action per form. Keep submitted fields in memory for a safe retry.
export function useReaderTask() {
  const busy = shallowRef(false)
  const error = shallowRef<number | null>(null)
  const limit = shallowRef<MailLimit>()
  async function run(task: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = null
    limit.value = undefined
    try {
      await task()
    } catch (err) {
      error.value = statusCode(err)
      if (err instanceof PressError) limit.value = err.limit
    } finally {
      busy.value = false
    }
  }
  const { text } = useReaderText()
  function message(invalid: string) {
    if (error.value === 422) return invalid
    if (error.value === 429)
      return text('请求过于频繁，请稍后再试。', 'Too many requests. Try again later.')
    if (error.value === 503)
      return text('邮件服务暂不可用，请稍后重试。', 'Mail is unavailable. Please try again later.')
    return text(
      '请求未完成，请检查网络后重试。',
      'Request incomplete. Check your connection and try again.',
    )
  }
  return { busy, error, run, message, limit }
}
