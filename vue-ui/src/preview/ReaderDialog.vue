<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ArrowLeftIcon, CloudIcon, CheckIcon } from '@heroicons/vue/24/outline'
import { useReaderText } from './readerText'
import { accountReady, accountRequest, setSession, viewer } from './readerAccount'
import { useOffers, type Offer } from './checkout'
import type { Issue, Resource } from './newsletter'
import PressLibrary from './PressLibrary.vue'
import ToolSheet from './ToolSheet.vue'
import ReaderLogin from './ReaderLogin.vue'
import ReaderSubscription from './ReaderSubscription.vue'
import SubscriptionPlans from './SubscriptionPlans.vue'

export type DialogPage = 'plans' | 'account' | 'preview' | 'archive'
export interface DialogEntry {
  page: DialogPage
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
const current = ref<DialogEntry>(props.start)
const history = ref<{ view: DialogEntry; top: number }[]>([])
const loggingOut = ref(false)
const failed = ref(false)
const view = computed(() => current.value.page)
const reading = computed(() => view.value === 'preview' || view.value === 'archive')
const showLogin = computed(() => view.value === 'account' && accountReady.value && !viewer.value)
const active = computed(() => viewer.value?.membership?.tier === 'pro')
const returned = computed(() =>
  current.value.returning?.owner === viewer.value?.account_id
    ? current.value.returning?.outcome
    : undefined,
)
const heading = computed(() => {
  if (view.value === 'preview') return text('全球早晚刊', 'Editions')
  if (view.value === 'archive') return text('历史刊物', 'Archive')
  if (view.value === 'plans') return text('订阅早晚刊', 'Subscribe')
  if (!viewer.value)
    return login.value?.enteringCode
      ? text('输入验证码', 'Enter code')
      : text('登录 HotDay', 'Sign in')
  return text('我的账户', 'My account')
})
const status = computed(() => {
  const member = viewer.value?.membership
  if (member?.tier === 'pro') return ''
  if (member?.pending) return returned.value === 'success' ? '' : text('待付款', 'Checkout pending')
  if (member && ['past_due', 'unpaid', 'incomplete'].includes(member.status))
    return text('付款未完成', 'Payment incomplete')
  return current.value.plan ? '' : text('免费读者', 'Free reader')
})
const expanded = computed(() => reading.value || (view.value === 'account' && active.value))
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
  () => viewer.value?.account_id,
  (id, old) => {
    if (old && old !== id) {
      // No selections, requests or account screens survive a change of reader.
      history.value = []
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
  if (!last) return emit('close')
  current.value = { ...last.view, resume: last.top }
  reset(last.top)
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
    class="reader-dialog"
    :title="heading"
    :wide="!showLogin"
    :expanded="expanded"
    :wrap-actions="reading"
    :lang="en ? 'en' : 'zh-CN'"
    @close="emit('close')"
  >
    <template #leading>
      <button
        v-if="history.some((step) => !active || step.view.page !== 'plans')"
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
      <button v-else-if="viewer" class="utility" data-action="preview" @click="navigate('/read')">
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
          @choose="(plan) => push({ page: 'account', plan })"
          @retry="load"
        />
        <div class="access">
          <span class="caption">{{
            viewer ? viewer.email : text('已有订阅？', 'Already subscribed?')
          }}</span>
          <button class="accent" data-action="existing-member" @click="navigate('/manage')">
            {{ viewer ? text('我的账户', 'Account') : text('登录', 'Sign in') }}
          </button>
        </div>
      </div>
      <div v-else-if="showLogin" class="press-live membership sign-in">
        <ReaderLogin ref="login" :plan="current.plan" @signed-in="reset()" />
      </div>
      <template v-else-if="viewer">
        <div class="account-line">
          <div>
            <bdi>{{ viewer.email }}</bdi
            ><span v-if="status">{{ status }}</span>
          </div>
          <button :disabled="loggingOut" data-action="logout" @click="logout">
            {{ text('退出登录', 'Sign out') }}
          </button>
        </div>
        <p v-if="failed" role="alert">
          {{ text('未能退出，请重试。', 'Sign out failed. Try again.') }}
        </p>
        <ReaderSubscription
          :key="viewer.account_id"
          :session="viewer"
          :plan="current.plan"
          token=""
          page="manage"
          :selection="returned ?? ''"
          :latest="latest"
          @scroll-top="reset()"
          @navigate="navigate"
          @close="emit('close')"
          @retry="emit('retry')"
        />
        <footer class="layout-tools">
          <div class="layout-status" role="status">
            <component :is="syncState === 'saved' ? CheckIcon : CloudIcon" aria-hidden="true" />
            <template v-if="syncState === 'error'">
              {{ text('热榜设置未同步', 'Feed settings not synced') }}
              <button class="utility" data-action="layout-retry" @click="emit('retrySync')">
                {{ text('重试', 'Retry') }}
              </button>
            </template>
            <template v-else>{{
              syncState === 'saved'
                ? text('热榜设置已同步', 'Feed settings synced')
                : text('正在同步热榜设置…', 'Syncing feed settings…')
            }}</template>
          </div>
          <nav :aria-label="text('热榜设置', 'Feed settings')">
            <button data-action="layout-following" @click="emit('settings', 'manage')">
              {{ text('管理关注', 'Following') }}
            </button>
            <button data-action="layout-sort" @click="emit('settings', 'sort')">
              {{ text('板块排序', 'Boards') }}
            </button>
            <button data-action="layout-display" @click="emit('settings', 'display')">
              {{ text('显示设置', 'Display') }}
            </button>
          </nav>
        </footer>
      </template>
      <p v-else class="loading" role="status">{{ text('正在读取账户…', 'Checking account…') }}</p>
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
.account-line button,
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
.account-line button:hover {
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
.account-line,
.access,
.account-line div {
  display: flex;
  align-items: center;
  gap: 4px 14px;
  overflow-wrap: anywhere;
}
.access {
  border-top: 1px solid var(--rule);
  padding-top: 12px;
  margin-top: 18px;
  gap: 8px;
  justify-content: center;
}
.account-line {
  justify-content: space-between;
  margin: 0 0 20px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--rule);
}
.account-line div {
  flex-wrap: wrap;
  min-width: 0;
}
.account-line span,
.account-line button,
.loading {
  color: var(--muted);
  font-size: var(--text-meta);
}
.layout-tools,
.layout-status,
.layout-tools nav {
  display: flex;
  align-items: center;
  gap: 0 18px;
  flex-wrap: wrap;
}
.layout-tools {
  justify-content: space-between;
  margin-top: 22px;
  border-top: 1px solid var(--rule);
  padding-top: 10px;
  font-size: var(--text-meta);
}
.layout-tools button {
  min-height: 40px;
}
.layout-tools button:hover {
  color: var(--accent);
}
.layout-status {
  gap: 6px;
  min-height: 32px;
  color: var(--muted);
}
.layout-status svg {
  width: 17px;
}
@media (max-width: 600px) {
  .layout-tools nav {
    width: 100%;
    justify-content: space-between;
    gap: 0 8px;
  }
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
  .account-line {
    font-size: var(--text-meta);
  }
  .back {
    width: 32px;
    margin-right: -4px;
  }
}
</style>
