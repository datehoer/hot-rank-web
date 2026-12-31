<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ArrowLeftIcon, ChevronRightIcon } from '@heroicons/vue/24/outline'
import { useReaderText } from './readerText'
import { accountReady, accountRequest, recovery, setSession, viewer } from './readerAccount'
import { useOffers, type Offer } from './checkout'
import type { Issue, Resource } from './newsletter'
import PressLibrary from './PressLibrary.vue'
import ToolSheet from './ToolSheet.vue'
import ReaderLogin from './ReaderLogin.vue'
import ReaderSubscription, { type MailDraft } from './ReaderSubscription.vue'
import ReaderDevices from './ReaderDevices.vue'
import ReaderOverview from './ReaderOverview.vue'
import SubscriptionPlans from './SubscriptionPlans.vue'

export type DialogPage = 'plans' | 'account' | 'preview' | 'archive'
export interface DialogEntry {
  page: DialogPage
  section?: 'devices' | 'billing' | 'mail'
  entry?: string
  before?: string
  resume?: number
  plan?: Offer
  returning?: { owner: string; outcome: string }
}
const props = defineProps<{
  start: DialogEntry
  latest: Resource<Issue>
  syncState: 'guest' | 'syncing' | 'saved' | 'error'
}>()
const emit = defineEmits<{
  close: []
  retry: []
  retrySync: []
  settings: [tool: 'manage' | 'sort' | 'display']
}>()
const { text, en } = useReaderText()
const { prices, unavailable, load } = useOffers()
const login = ref<InstanceType<typeof ReaderLogin>>()
const content = ref<HTMLElement>()
const current = ref<DialogEntry>({
  ...props.start,
  section:
    props.start.returning?.owner && props.start.returning.owner === viewer.value?.account_id
      ? 'billing'
      : props.start.section,
})
const history = ref<{ view: DialogEntry; top: number }[]>([])
const loggingOut = ref(false)
const failed = ref(false)
const view = computed(() => current.value.page)
const reading = computed(() => view.value === 'preview' || view.value === 'archive')
const showLogin = computed(
  () => view.value === 'account' && accountReady.value && !viewer.value && !recovery.value,
)
const active = computed(() => viewer.value?.membership?.tier === 'pro')
const returned = computed(() =>
  current.value.returning?.owner === viewer.value?.account_id
    ? current.value.returning?.outcome
    : undefined,
)
const mailDraft = ref<MailDraft>()
const detail = computed(
  () => current.value.section ?? (current.value.plan || returned.value ? 'billing' : undefined),
)
const heading = computed(() => {
  if (view.value === 'preview') return text('全球早晚刊', 'Editions')
  if (view.value === 'archive') return text('历史刊物', 'Archive')
  if (view.value === 'plans') return text('订阅早晚刊', 'Subscribe')
  if (!viewer.value)
    return login.value?.enteringCode
      ? text('输入验证码', 'Enter code')
      : text('登录 HotDay', 'Sign in')
  if (detail.value === 'devices') return text('登录设备', 'Devices')
  if (detail.value === 'billing') return text('我的订阅', 'Subscription')
  if (detail.value === 'mail') return text('邮件设置', 'Email settings')
  return text('我的账户', 'Account')
})
const showBack = computed(
  () =>
    (view.value === 'account' && viewer.value && detail.value) ||
    history.value.some((step) => !active.value || step.view.page !== 'plans'),
)
watch(
  [view, active],
  ([page, pro]) => {
    if (page === 'plans' && pro) {
      current.value = { page: 'account' }
      reset()
    }
  },
  { immediate: true },
)
watch(
  view,
  (page) => {
    if (page === 'plans' && !prices.value) void load()
  },
  { immediate: true },
)
watch(
  () => viewer.value?.reader_key ?? recovery.value?.readerKey,
  (id, old) => {
    if (old && old !== id) {
      mailDraft.value = undefined
      // No selections, requests or account screens survive a change of reader.
      history.value = []
      if (view.value !== 'account') return
      current.value = { page: 'account' }
    }
  },
)
function reset(top = 0) {
  void nextTick(() => {
    if (!content.value) return
    content.value.scrollTop = top
    if (!showLogin.value) content.value.focus({ preventScroll: true })
  })
}
onMounted(() => {
  if (view.value === 'account' && viewer.value) reset()
})
function push(next: DialogEntry, replace = false) {
  const prior = history.value[history.value.length - 1]?.view
  if (
    !replace &&
    prior?.page === next.page &&
    prior.section === next.section &&
    next.entry === prior.entry &&
    next.before === prior.before &&
    next.plan === prior.plan
  )
    return back()
  if (!replace) history.value.push({ view: current.value, top: content.value?.scrollTop ?? 0 })
  current.value = next
  reset()
}
function back() {
  let last = history.value.pop()
  while (active.value && last?.view.page === 'plans') last = history.value.pop()
  if (!last && view.value === 'account' && detail.value && viewer.value) {
    current.value = { page: 'account' }
    return reset()
  }
  if (!last) return emit('close')
  current.value = { ...last.view, resume: last.top }
  reset(last.top)
}
function open(section: DialogEntry['section']) {
  push({ page: 'account', section })
}
function navigate(path: string) {
  const [, name, entry, before] = path.split('/')
  if (name === 'archive') push({ page: 'archive', entry, before }, view.value === 'archive')
  else if (name === 'read' || name === 'issue') push({ page: 'preview', entry })
  else if (name === 'subscribe') push({ page: active.value ? 'account' : 'plans' })
  else if (name === 'manage') push({ page: 'account' })
}
async function logout() {
  const account = viewer.value
  if (!account || loggingOut.value) return
  loggingOut.value = true
  failed.value = false
  try {
    await accountRequest('logout', {}, account.account_id)
    if (viewer.value?.account_id === account.account_id) setSession({ authenticated: false })
    emit('close')
  } catch {
    failed.value = true
  } finally {
    loggingOut.value = false
  }
}
function ready() {
  const resume = current.value.resume
  if (resume) reset(resume)
}
</script>

<template>
  <ToolSheet
    v-if="view !== 'account' || !recovery"
    class="reader-dialog"
    :title="heading"
    :wide="!showLogin"
    :expanded="reading"
    :wrap-actions="reading"
    :lang="en ? 'en' : 'zh-CN'"
    @close="emit('close')"
  >
    <template #leading>
      <button
        v-if="showBack"
        class="back"
        :aria-label="text('返回', 'Back')"
        data-action="dialog-back"
        @click="back"
      >
        <ArrowLeftIcon />
      </button>
    </template>
    <template #actions>
      <div v-if="reading" class="edition-actions">
        <button v-if="view === 'preview'" data-action="archive" @click="navigate('/archive')">
          {{ text('往期', 'Archive') }}
        </button>
        <button v-else @click="navigate('/read')">
          {{ text('最新一期', 'Latest') }}
        </button>
        <button
          v-if="!active"
          class="subscribe"
          data-action="subscribe"
          @click="navigate('/subscribe')"
        >
          {{ text('订阅', 'Subscribe') }}
        </button>
      </div>
      <button
        v-else-if="view === 'plans'"
        class="utility"
        data-action="preview"
        @click="navigate('/read')"
      >
        {{ text('试读本期', 'Preview') }}
      </button>
      <button
        v-else-if="viewer && detail && detail !== 'devices'"
        class="utility read-now"
        data-action="preview"
        @click="navigate('/read')"
      >
        {{ active ? text('阅读本期', 'Read') : text('试读本期', 'Preview') }}
      </button>
    </template>
    <section ref="content" class="dialog-page" tabindex="-1">
      <PressLibrary
        v-if="reading"
        embedded
        :key="view + (current.entry ?? '') + (current.before ?? '')"
        :page="view === 'archive' ? 'archive' : current.entry ? 'issue' : 'read'"
        :entry="current.entry ?? ''"
        :before="current.before ?? ''"
        :latest="latest"
        @navigate="navigate"
        @close="emit('close')"
        @ready="ready"
        @retry="emit('retry')"
      />
      <div v-else-if="view === 'plans'" class="press-live membership catalog">
        <SubscriptionPlans
          :prices="prices"
          :unavailable="unavailable"
          :hide-sample="viewer?.sample_claimed"
          @choose="(plan) => push({ page: 'account', section: 'billing', plan })"
          @retry="load"
        />
        <div class="access">
          <bdi v-if="viewer" class="caption">{{ viewer.full_email ?? viewer.email }}</bdi>
          <span v-else class="caption">{{ text('已有订阅？', 'Already subscribed?') }}</span>
          <button class="accent" data-action="existing-member" @click="navigate('/manage')">
            {{ viewer ? text('我的账户', 'Account') : text('登录', 'Sign in') }}
          </button>
        </div>
      </div>
      <div v-else-if="showLogin" class="press-live membership sign-in">
        <ReaderLogin ref="login" :plan="current.plan" @signed-in="reset()" />
      </div>
      <template v-else-if="viewer">
        <template v-if="!detail">
          <ReaderOverview
            :session="viewer"
            :sync-state="syncState"
            @settings="emit('settings', $event)"
            @open="open"
            @retry-sync="emit('retrySync')"
          />
          <footer class="sign-out">
            <p v-if="failed" role="alert">
              {{ text('未能退出，请重试。', 'Sign out failed. Try again.') }}
            </p>
            <button class="logout" :disabled="loggingOut" data-action="logout" @click="logout">
              {{ loggingOut ? text('正在退出…', 'Signing out…') : text('退出登录', 'Sign out') }}
            </button>
          </footer>
        </template>
        <ReaderDevices
          v-else-if="detail === 'devices'"
          :session="viewer"
          :key="viewer.account_id"
          @logout-all="emit('close')"
        />
        <template v-else>
          <ReaderSubscription
            :key="viewer.account_id + detail"
            :section="detail"
            :session="viewer"
            :plan="current.plan"
            :draft="mailDraft"
            token=""
            page="manage"
            :selection="returned ?? ''"
            :latest="latest"
            @save-draft="mailDraft = $event"
            @plan-change="current.plan = $event"
            @scroll-top="reset()"
            @navigate="navigate"
            @close="emit('close')"
            @retry="emit('retry')"
          />
          <button
            v-if="detail === 'billing' && active"
            class="next-link"
            data-action="account-mail"
            @click="open('mail')"
          >
            {{ text('早晚刊邮件设置', 'Edition email settings')
            }}<ChevronRightIcon aria-hidden="true" />
          </button>
          <button
            v-else-if="detail === 'mail' && !active"
            class="next-link"
            data-action="account-billing"
            @click="open('billing')"
          >
            {{ text('查看订阅方案', 'View plans') }}<ChevronRightIcon aria-hidden="true" />
          </button>
        </template>
      </template>
      <p v-else-if="!recovery" class="loading" role="status">
        {{ text('正在读取账户…', 'Checking account…') }}
      </p>
    </section>
  </ToolSheet>
</template>

<style scoped>
.back {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  margin-left: -10px;
  border-radius: 50%;
  flex: none;
}
.back svg {
  width: 22px;
}
.back:hover {
  background: var(--wash);
}
.utility,
.edition-actions,
.logout,
.access button {
  font-size: var(--text-meta);
  line-height: 22px;
  min-height: 40px;
  white-space: nowrap;
  flex: none;
}
.utility,
.subscribe,
.edition-actions button:hover,
.logout:hover {
  color: var(--accent);
}
.utility:hover,
.subscribe:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}
.edition-actions {
  display: flex;
  gap: 20px;
}
.dialog-page {
  --header-height: 0px;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  outline: none;
  /* Keep focus outlines and row hovers inside the scrollable area. */
  padding-inline: 10px;
  margin-inline: -10px;
}
.dialog-page :deep(.press-live) {
  width: auto;
  max-width: none;
  padding: 0;
}
.dialog-page :deep(.membership .management.gate) {
  margin: 0;
  max-width: none;
}
.dialog-page :deep(.read .feature) {
  grid-template-columns: 18% minmax(0, 1fr);
  gap: 28px;
}
.dialog-page :deep(.read .headline) {
  font-size: clamp(24px, 2.4vw, 32px);
}
.dialog-page :deep(.read .intro) {
  gap: 12px;
}
.access {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  overflow-wrap: anywhere;
  border-top: 1px solid var(--rule);
  padding-top: 12px;
  margin-top: 18px;
  gap: 8px;
  justify-content: center;
}
.sign-out {
  border-top: 1px solid var(--rule);
  margin-top: 6px;
  padding-top: 6px;
  text-align: center;
}
.sign-out button {
  min-height: 44px;
  padding-inline: 18px;
}
.logout,
.loading {
  color: var(--muted);
  font-size: var(--text-meta);
}
.next-link {
  border-top: 1px solid var(--rule);
  margin-top: 22px;
  padding-top: 14px;
  min-height: 46px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: 100%;
}
.next-link:hover {
  color: var(--accent);
}
.next-link svg {
  width: 17px;
}
@media (max-width: 390px) {
  .read-now {
    display: none;
  }
}
@media (max-width: 600px) {
  .dialog-page :deep(.read .feature) {
    gap: 14px;
    grid-template-columns: minmax(0, 1fr) 24%;
  }
  .dialog-page :deep(.read .headline) {
    font-size: 21px;
  }
  .edition-actions {
    gap: 20px;
    justify-content: space-between;
  }
  .back {
    width: 32px;
    margin-right: -4px;
  }
}
</style>
