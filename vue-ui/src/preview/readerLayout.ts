import { computed, onBeforeUnmount, onMounted, shallowRef, watch, type Ref } from 'vue'
import { pilot } from './newsletter'
import { accountRequest, recovery, refreshSession, updateAccount, viewer } from './readerAccount'

export interface Layout {
  order: string[]
  hidden: string[]
  following: string[]
  columns: number
  wrap: boolean
  dark: boolean
  banner: boolean
  locale: 'zh' | 'en'
}

interface Draft {
  readerKey: string
  pending: Partial<Layout>
}

interface Sync extends Draft {
  owner: string
  initial?: Layout
  inFlight?: Partial<Layout>
  refresh: boolean
}

const prefix = 'hotday-review-'
function storageKey(key: keyof Layout) {
  return prefix + (key === 'banner' ? 'show-edition' : key)
}

function readGuest(): Layout {
  const guest: Layout = {
    order: [],
    hidden: [],
    following: [],
    columns: 0,
    wrap: false,
    dark: false,
    banner: true,
    locale: 'zh',
  }
  if (import.meta.env.SSR) return guest
  for (const key of Object.keys(guest) as (keyof Layout)[]) {
    try {
      const raw = localStorage.getItem(storageKey(key))
      if (raw === null) continue
      if (key === 'locale') {
        guest.locale = raw === 'en' ? 'en' : 'zh'
        continue
      }
      const value: unknown = JSON.parse(raw)
      if (key === 'columns') {
        if (typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 6)
          guest.columns = value
      } else if (key === 'order' || key === 'hidden' || key === 'following') {
        // A stale or corrupt local board name must not block the first account save.
        if (Array.isArray(value) && value.every((item) => typeof item === 'string'))
          guest[key] = [...new Set(value)]
            .filter((name) => name.trim() && [...name].length <= 120 && !/\p{Cc}/u.test(name))
            .slice(0, 256)
      } else if (typeof value === 'boolean') guest[key] = value
    } catch {
      // Private browsing or a malformed legacy preference.
    }
  }
  return guest
}

export function useReaderLayout(locale: Ref<string>) {
  let guest = readGuest()
  const current = shallowRef(guest)
  const syncState = shallowRef<'guest' | 'syncing' | 'saved' | 'error'>('guest')
  let session: Sync | undefined
  let draft: Draft | undefined
  let channel: BroadcastChannel | undefined

  function apply(layout: Layout) {
    current.value = layout
    locale.value = layout.locale
  }

  // Serialize writes per login, keeping newer edits separate from the request in flight.
  async function save(state: Sync) {
    if (state !== session || state.inFlight) return
    const changes = state.initial ?? state.pending
    if (!Object.keys(changes).length) return
    if (!state.initial) state.pending = {}
    state.inFlight = changes
    syncState.value = 'syncing'
    try {
      const { layout } = await accountRequest<{ layout: Layout }>(
        'layout',
        { changes, initialize: !!state.initial },
        state.owner,
      )
      if (state !== session) return
      state.initial = undefined
      updateAccount(state.owner, { layout })
      apply({ ...layout, ...state.pending })
      channel?.postMessage(state.owner)
    } catch {
      if (state !== session) return
      if (!state.initial) state.pending = { ...changes, ...state.pending }
      state.inFlight = undefined
      syncState.value = 'error'
      return
    }
    state.inFlight = undefined
    if (Object.keys(state.pending).length) return void save(state)
    syncState.value = 'saved'
    if (state.refresh) {
      state.refresh = false
      void refreshSession()
    }
  }

  function retrySync() {
    if (session) void save(session)
  }

  watch(
    [
      () => viewer.value?.account_id,
      () => viewer.value?.layout,
      () => (viewer.value ? undefined : recovery.value?.readerKey),
    ],
    ([owner, layout, recovering]) => {
      const readerKey = viewer.value?.reader_key ?? owner ?? recovering
      if (session && session.owner !== owner) {
        // A 401 clears viewer before save() catches it. Keep just this reader's
        // edits in memory, never the initial guest import or a full cloud copy.
        if (readerKey && session.readerKey === readerKey) {
          const sent = session.initial ? undefined : session.inFlight
          draft = { readerKey, pending: { ...sent, ...session.pending } }
        }
        session = undefined
      }
      if (draft && draft.readerKey !== readerKey) draft = undefined
      if (recovering) {
        draft ??= { readerKey: recovering, pending: {} }
        syncState.value = 'error'
      } else if (!owner || !readerKey) {
        apply(guest)
        syncState.value = 'guest'
      } else if (!session) {
        session = {
          owner,
          readerKey,
          initial: layout ? undefined : guest,
          pending: draft?.pending ?? {},
          refresh: false,
        }
        draft = undefined
        apply({ ...(layout ?? guest), ...session.pending })
        if (layout && !Object.keys(session.pending).length) syncState.value = 'saved'
        else void save(session)
      } else if (layout && !session.inFlight) {
        session.initial = undefined
        apply({ ...layout, ...session.pending })
        if (!Object.keys(session.pending).length) syncState.value = 'saved'
      }
    },
    { immediate: true, flush: 'sync' },
  )

  function change<K extends keyof Layout>(key: K, value: Layout[K]) {
    const previous = current.value[key]
    if (
      previous === value ||
      (Array.isArray(value) && JSON.stringify(previous) === JSON.stringify(value))
    )
      return
    current.value = { ...current.value, [key]: value }
    const state = session
    if (state) {
      state.pending[key] = value
      syncState.value = 'syncing'
      // Board order + hidden boards and the display form each save as one patch.
      queueMicrotask(() => void save(state))
    } else if (draft) {
      draft.pending[key] = value
    } else {
      guest = current.value
      try {
        localStorage.setItem(
          storageKey(key),
          key === 'locale' ? guest.locale : JSON.stringify(value),
        )
      } catch {
        // In-memory preferences remain usable without storage.
      }
    }
  }
  watch(locale, (value) => change('locale', value === 'en' ? 'en' : 'zh'), { flush: 'sync' })
  function field<K extends keyof Layout>(key: K) {
    return computed<Layout[K]>({
      get: () => current.value[key],
      set: (value) => change(key, value),
    })
  }

  function storageChanged(event: StorageEvent) {
    if (event.key !== null && !event.key.startsWith(prefix)) return
    guest = readGuest()
    if (!session && !draft) apply(guest)
  }
  onMounted(() => {
    window.addEventListener('storage', storageChanged)
    if (!pilot) return
    window.addEventListener('online', retrySync)
    try {
      channel = new BroadcastChannel('hotday-layout')
      channel.onmessage = ({ data }) => {
        if (!session || data !== session.owner) return
        if (session.inFlight) session.refresh = true
        else void refreshSession()
      }
    } catch {
      // readerAccount also refreshes on tab activation.
    }
  })
  onBeforeUnmount(() => {
    session = undefined
    draft = undefined
    window.removeEventListener('online', retrySync)
    window.removeEventListener('storage', storageChanged)
    channel?.close()
  })

  return {
    order: field('order'),
    hidden: field('hidden'),
    following: field('following'),
    maxColumns: field('columns'),
    wrap: field('wrap'),
    dark: field('dark'),
    banner: field('banner'),
    syncState,
    retrySync,
  }
}
