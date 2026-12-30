import { computed, ref } from 'vue'

export const people = [
  'total',
  'confirmed',
  'active',
  'morning',
  'evening',
  'paused',
  'suppressed',
  'added',
  'unsubscribed',
] as const
export const metrics = [
  'expected',
  'submitted',
  'received',
  'failed',
  'unknown',
  'skipped',
  'delayed',
  'bounced',
] as const

type Issue = Record<(typeof metrics)[number], number> & {
  id: number
  number: string
  date: string
  slot: 'morning' | 'evening'
  state: string
  validated: boolean
  version: number
  title: string
  started: boolean
  paused: boolean
  estimate: number
  downloads: number
  first: number
  manual: number
  tests: number
  ratings: [number, number, number]
}

interface Overview {
  now: string
  start: string | null
  end: string | null
  counts: Record<(typeof people)[number], number>
  issues: Issue[]
  rejections: { number: string; reason: string; created_at: string }[]
}

interface Delivery {
  id: number
  subscriber_id: number | null
  email: string
  kind: string
  status: string
  attempts: number
  reason: string
  created_at: string
  submitted_at: string | null
  received_at: string | null
  retry_at: string | null
}

interface Detail {
  deliveries: Delivery[]
  events: {
    id: number
    delivery_id: number | null
    reason: string
    action: string
    created_at: string
  }[]
}

type Action = 'start' | 'pause' | 'resume' | 'test' | 'drain' | 'reconcile' | 'retry' | 'manual'

export function useDesk() {
  const key = ref('')
  const start = ref('')
  const end = ref('')
  const data = ref<Overview>()
  const issue = ref<Issue>()
  const detail = ref<Detail>()
  const tab = ref<'deliveries' | 'events'>('deliveries')
  const busy = ref(false)
  const error = ref('')
  const result = ref<{ action: Action; count: number }>()
  const manual = ref<Delivery>()
  const reason = ref('')
  const ready = computed(() => issue.value?.state === 'published' && issue.value.validated)

  // Never persist the bearer key. A new document always requires authentication.
  function logout() {
    key.value = start.value = end.value = error.value = reason.value = ''
    data.value = issue.value = detail.value = result.value = manual.value = undefined
    tab.value = 'deliveries'
  }

  async function api<T>(path: string, body?: object): Promise<T> {
    const response = await fetch('/api/press/admin' + path, {
      ...(body && { method: 'POST', body: JSON.stringify(body) }),
      headers: { Authorization: 'Bearer ' + key.value, 'Content-Type': 'application/json' },
      cache: 'no-store',
      signal: AbortSignal.timeout(30000),
    })
    if (response.status === 401) {
      logout()
      throw new Error('unauthorized')
    }
    if (!response.ok) throw new Error((await response.json()).detail)
    return response.json()
  }

  async function run(work: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    result.value = undefined
    try {
      await work()
    } catch (e) {
      error.value = e instanceof Error && /^[a-z_]+$/.test(e.message) ? e.message : 'network'
    } finally {
      busy.value = false
    }
  }

  async function load() {
    const query = new URLSearchParams()
    if (start.value) query.set('start', start.value)
    if (end.value) query.set('end', end.value)
    const overview = await api<Overview>('?' + query)
    const selected = overview.issues.find((i) => i.id === issue.value?.id) ?? overview.issues[0]
    const records = selected ? await api<Detail>('/' + selected.id) : undefined
    data.value = overview
    issue.value = selected
    detail.value = records
    manual.value = undefined
    reason.value = ''
  }

  function select(next: Issue) {
    return run(async () => {
      detail.value = await api<Detail>('/' + next.id)
      issue.value = next
      manual.value = undefined
      reason.value = ''
      tab.value = 'deliveries'
    })
  }

  function operate(action: Action, job?: Delivery) {
    const id = issue.value?.id
    if (!id) return
    return run(async () => {
      const { count } = await api<{ count: number }>('/' + id, {
        action,
        delivery_id: action === 'retry' ? job?.id : undefined,
        subscriber_id: action === 'manual' ? job?.subscriber_id : undefined,
        reason: action === 'manual' ? reason.value.trim() : undefined,
      })
      result.value = { action, count }
      await load()
    })
  }

  return {
    key,
    start,
    end,
    data,
    issue,
    detail,
    tab,
    busy,
    error,
    result,
    manual,
    reason,
    ready,
    logout,
    select,
    operate,
    refresh: () => run(load),
  }
}
