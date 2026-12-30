<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { XMarkIcon, ArrowLeftIcon } from '@heroicons/vue/24/outline'
import { useReaderText } from './readerText'
import { accountReady, accountRequest, setSession, viewer } from './readerAccount'
import { useOffers, type Offer } from './checkout'
import type { Issue, Resource } from './newsletter'
import PressLibrary from './PressLibrary.vue'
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
const props = defineProps<{ start: DialogEntry; latest: Resource<Issue> }>()
const emit = defineEmits<{ close: []; retry: [] }>()
const { text, en } = useReaderText()
const { prices, unavailable, load } = useOffers()
const box = ref<HTMLDialogElement>()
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
  if (view.value === 'preview') return text('全球早晚刊', 'Daily editions')
  if (view.value === 'archive') return text('历史刊物', 'Archive')
  if (view.value === 'plans') return text('订阅方案', 'Subscription plans')
  if (!viewer.value) return 'HotDay'
  return active.value ? text('会员中心', 'Member account') : text('我的账户', 'My account')
})
const status = computed(() => {
  const member = viewer.value?.membership
  if (member?.tier === 'pro') return 'HotDay Pro'
  if (member?.pending) return text('待付款', 'Checkout pending')
  if (member && ['past_due', 'unpaid', 'incomplete'].includes(member.status))
    return text('付款未完成', 'Payment incomplete')
  return text('免费读者', 'Free reader')
})
let previous: HTMLElement | null
const outside = ref(false)
onMounted(() => {
  previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
  box.value?.showModal()
  if (!showLogin.value) content.value?.focus({ preventScroll: true })
  else box.value?.querySelector<HTMLInputElement>('#login-email')?.focus()
})
onBeforeUnmount(() => {
  box.value?.close()
  if (previous?.isConnected) previous.focus({ preventScroll: true })
})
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
  <dialog
    ref="box"
    class="reader-dialog"
    :class="{ compact: showLogin, reading }"
    :lang="en ? 'en' : 'zh-CN'"
    aria-labelledby="reader-dialog-title"
    @cancel.prevent="emit('close')"
    @pointerdown="outside = $event.target === $event.currentTarget"
    @click.self="outside && emit('close')"
  >
    <div class="reader-window">
      <div class="toolbar">
        <button
          v-if="history.some((step) => !active || step.view.page !== 'plans')"
          class="icon"
          :aria-label="text('返回', 'Back')"
          data-action="dialog-back"
          @click="back"
        >
          <ArrowLeftIcon />
        </button>
        <h2 id="reader-dialog-title">{{ heading }}</h2>
        <button
          v-if="view === 'preview'"
          class="utility"
          data-action="archive"
          @click="navigate('/archive')"
        >
          {{ text('往期', 'Archive') }}
        </button>
        <button v-if="view === 'archive'" class="utility" @click="navigate('/read')">
          {{ text('最新一期', 'Latest') }}
        </button>
        <button
          v-if="reading"
          class="subscribe"
          data-action="subscribe"
          @click="navigate('/subscribe')"
        >
          {{ active ? text('会员中心', 'Account') : text('订阅', 'Subscribe') }}
        </button>
        <button
          v-if="view === 'plans'"
          class="utility"
          data-action="existing-member"
          @click="navigate('/manage')"
        >
          {{ viewer ? text('我的账户', 'Account') : text('已有订阅？登录', 'Sign in') }}
        </button>
        <button
          v-if="view === 'account' && viewer"
          class="utility"
          :disabled="loggingOut"
          data-action="logout"
          @click="logout"
        >
          {{ text('退出登录', 'Sign out') }}
        </button>
        <button
          class="icon close"
          :aria-label="text('关闭', 'Close')"
          data-action="dialog-close"
          @click="emit('close')"
        >
          <XMarkIcon />
        </button>
      </div>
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
          <div class="offer-title">
            <h1 class="headline">{{ text('订阅全球早晚刊', 'Subscribe to HotDay') }}</h1>
            <button class="accent" data-action="preview" @click="navigate('/read')">
              {{ text('试读本期 →', 'Preview issue →') }}
            </button>
          </div>
          <p class="caption">
            {{
              text(
                'Demo 每个邮箱可领一期样刊，免费和 Pro 共用一次领取机会。不会每天发刊。',
                'One sample per email across both plans. No daily delivery during the demo.',
              )
            }}
          </p>
          <SubscriptionPlans
            :prices="prices"
            :unavailable="unavailable"
            :hide-sample="viewer?.sample_claimed"
            @choose="(plan) => push({ page: 'account', plan })"
            @retry="load"
          />
        </div>
        <div v-else-if="showLogin" class="press-live membership sign-in">
          <ReaderLogin :plan="current.plan" @signed-in="reset()" />
        </div>
        <template v-else-if="viewer">
          <div class="account-line">
            <div>
              <bdi>{{ viewer.email }}</bdi
              ><span>{{ status }}</span>
            </div>
            <button data-action="preview" @click="navigate('/read')">
              {{
                active ? text('阅读本期 →', 'Read issue →') : text('试读本期 →', 'Preview issue →')
              }}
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
        </template>
        <p v-else class="loading" role="status">{{ text('正在读取账户…', 'Checking account…') }}</p>
      </section>
    </div>
  </dialog>
</template>

<style scoped>
.reader-dialog {
  --header-height: 0px;
  margin: auto;
  padding: 0;
  width: min(940px, calc(100% - 60px));
  max-width: none;
  max-height: none;
  color: var(--ink);
  background: var(--paper);
  border: 1px solid var(--rule);
  border-radius: 10px;
  box-shadow: 0 22px 100px #07162933;
  font: 400 var(--text-body) / 1.6 var(--sans);
  overflow: hidden;
}
.reader-dialog::backdrop {
  background: rgb(13 22 33 / 42%);
  backdrop-filter: blur(3px);
}
.reader-dialog.compact {
  width: min(520px, calc(100% - 48px));
}
.reader-dialog.reading {
  width: min(840px, calc(100% - 48px));
}
.reader-window {
  max-height: min(92dvh, 1020px);
  display: flex;
  flex-direction: column;
  --pad: clamp(24px, 3vw, 40px);
}
.toolbar,
.account-line,
.offer-title {
  display: flex;
  align-items: center;
  gap: 18px;
}
.toolbar {
  flex: none;
  min-height: 64px;
  margin-inline: var(--pad);
  border-bottom: 1px solid var(--rule);
}
.toolbar h2 {
  margin-right: auto;
  font: 700 20px/1.3 var(--serif);
  color: var(--ink);
}
.toolbar button,
.account-line button,
.offer-title button {
  min-height: 44px;
  font-size: var(--text-meta);
}
.toolbar .icon {
  width: 40px;
  display: grid;
  place-items: center;
  flex: none;
}
.toolbar .icon:first-child {
  margin-left: -9px;
}
.toolbar .close {
  margin-right: -9px;
}
.icon svg {
  width: 22px;
  height: 22px;
}
.toolbar .subscribe {
  background: var(--navy);
  color: white;
  border-radius: 4px;
  min-height: 36px;
  padding: 6px 16px;
}
.dark .toolbar .subscribe {
  background: var(--ink);
  color: var(--paper);
}
.toolbar .utility,
.account-line button {
  color: var(--accent);
}
.toolbar button:hover,
.account-line button:hover {
  text-decoration: underline;
}
.dialog-page {
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  padding: clamp(22px, 3.3vw, 38px) var(--pad) var(--pad);
  outline: none;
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
.dialog-page :deep(.membership .management) {
  gap: 26px 40px;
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
.offer-title,
.account-line {
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 2px 16px;
}
.catalog > p {
  margin: 10px 0 24px;
}
.account-line {
  margin: -10px 0 20px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--rule);
}
.account-line div {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px 14px;
  overflow-wrap: anywhere;
}
.account-line span {
  color: var(--muted);
  font-size: 14px;
}
.loading {
  padding: 20px 0;
  color: var(--muted);
}
.reader-dialog[open] {
  animation: show-reader 0.18s ease-out;
}
@keyframes show-reader {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
}
@media (prefers-reduced-motion: reduce) {
  .reader-dialog[open] {
    animation: none;
  }
}
@media (max-width: 700px) {
  .reader-dialog,
  .reader-dialog.reading,
  .reader-dialog.compact {
    width: calc(100% - 20px);
    border-radius: 10px;
  }
  .reader-window {
    --pad: 18px;
    max-height: 94dvh;
  }
  .toolbar {
    min-height: 56px;
    gap: 10px;
  }
  .toolbar h2 {
    font-size: 17px;
  }
  .toolbar .icon {
    width: 32px;
  }
  .toolbar .subscribe {
    padding: 5px 11px;
  }
  .offer-title .headline {
    font-size: 23px;
  }

  .dialog-page :deep(.read .headline) {
    font-size: 21px;
  }
  .catalog > p {
    margin: 5px 0 16px;
  }
  .account-line {
    font-size: 14px;
    margin-bottom: 16px;
  }
  .dialog-page :deep(.membership .management) {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 600px) {
  .dialog-page :deep(.read .feature) {
    gap: 14px;
    grid-template-columns: minmax(0, 1fr) 24%;
  }
}
@media (max-width: 365px) {
  .reader-window {
    --pad: 14px;
  }
  .toolbar {
    gap: 6px;
  }
  .toolbar .subscribe {
    padding: 5px 8px;
  }
  .toolbar h2 {
    font-size: 16px;
  }
}
</style>
