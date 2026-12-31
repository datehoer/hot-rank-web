<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useReaderText } from './readerText'
import {
  pilot,
  pressRequest,
  useIssueText,
  usePreferenceText,
  useReaderTask,
  type Preferences,
  type Issue,
  type Resource,
  type SubscriptionPage,
} from './newsletter'
import { openCheckout, paidPlan, useOffers, type Offer } from './checkout'
import SubscriptionForm from './SubscriptionForm.vue'
import ReaderPreferences from './ReaderPreferences.vue'
import {
  accountRequest,
  enroll,
  recovery,
  updateAccount,
  type Account,
  type Reader,
} from './readerAccount'
import ReaderBilling from './ReaderBilling.vue'
import TestCard from './TestCard.vue'

export interface MailDraft {
  owner: string
  changes: Partial<Preferences>
  submitted: boolean
  status: Reader['status']
}
interface Inspection extends Preferences {
  sample_claimed?: boolean
  plan?: Offer
  email: string
  billing_enabled?: boolean
  issue_id?: number
  rating?: number
  comment?: string
}
const props = defineProps<{
  page: SubscriptionPage
  session?: Account
  section?: 'mail' | 'billing'
  draft?: MailDraft
  plan?: Offer
  token: string
  selection: string
  latest: Resource<Issue>
}>()
const emit = defineEmits<{
  close: []
  saveDraft: [draft?: MailDraft]
  navigate: [path: string]
  retry: []
  manage: []
  scrollTop: []
  planChange: [plan?: Offer]
}>()
const { text, en } = useReaderText()
const { date } = useIssueText()
const { description } = usePreferenceText()
const { run, busy, error, message } = useReaderTask()
const root = ref<HTMLElement>()
const field = ref<HTMLElement>()
const info = ref<Inspection>()
const reader = ref<Reader | undefined>(props.session?.reader)
const confirmed = ref('')
const entitled = ref(props.session?.membership?.tier === 'pro')
const showSettings = computed(() => !pilot || entitled.value)
const { name, load, prices, unavailable } = useOffers()
const sampleQueued = ref<boolean>()
const paid = computed(() => paidPlan(info.value?.plan))
const unsubscribed = ref(false)
const removing = ref(false)
function preferences(data?: Reader): Preferences {
  return {
    slot: data?.slot ?? 'both',
    format: data?.format ?? 'light',
    weekdays: data?.weekdays ?? false,
  }
}
const prefs = ref<Preferences>(preferences(reader.value))
watch(
  () => props.session?.reader,
  (data) => {
    if (!data || busy.value) return
    const prior = reader.value
    if (
      !prior ||
      (prefs.value.slot === prior.slot &&
        prefs.value.format === prior.format &&
        prefs.value.weekdays === prior.weekdays)
    )
      prefs.value = preferences(data)
    if (data.status !== prior?.status) removing.value = false
    reader.value = data
  },
)
watch(
  () => props.session?.membership?.tier,
  (tier) => {
    if (tier) entitled.value = tier === 'pro'
  },
)
const duration = ref('7')
const until = ref('')
const comment = ref('')
const rating = ref<number>()
const saved = ref(false)
const initial = computed(
  () => props.page === 'subscribe' || (props.page === 'manage' && !props.token && !props.session),
)
const heading = computed(
  () =>
    ({
      subscribe: pilot ? text('订阅方案', 'Plans') : text('邮件订阅', 'Subscribe'),
      confirm: pilot ? text('验证邮箱', 'Verify email') : text('确认订阅', 'Confirmation'),
      manage: entitled.value
        ? text('会员中心', 'Member account')
        : pilot && props.token
          ? text('我的订阅', 'Subscription')
          : text('管理订阅', 'Manage subscription'),
      unsubscribe: text('退订', 'Unsubscribe'),
      feedback: text('本期评价', 'Issue feedback'),
    })[props.page],
)
const options = computed(() => [
  text('有帮助', 'Helpful'),
  text('一般', 'Neutral'),
  text('没有帮助', 'Not helpful'),
])
const current = ref<
  'view' | 'sample' | 'free_sample' | 'preferences' | 'pause' | 'resume' | 'unsubscribe'
>('view')
// A request may expire after the user clicked Save. Keep only the edited
// fields, and never replay a sample, delivery switch or billing action.
watch(
  recovery,
  (lost) => {
    const account = props.session
    if (
      !account ||
      props.section !== 'mail' ||
      lost?.readerKey !== account.reader_key ||
      !reader.value
    )
      return
    const base = preferences(reader.value)
    const changes: Partial<Preferences> = {}
    if (prefs.value.slot !== base.slot) changes.slot = prefs.value.slot
    if (prefs.value.format !== base.format) changes.format = prefs.value.format
    if (prefs.value.weekdays !== base.weekdays) changes.weekdays = prefs.value.weekdays
    emit('saveDraft', {
      owner: account.reader_key,
      changes,
      status: reader.value.status,
      submitted: busy.value && current.value === 'preferences',
    })
  },
  { flush: 'sync' },
)
const feedbackError = computed(() =>
  error.value === 403
    ? text('会员状态已变化，请刷新后重试。', 'Your membership has changed. Refresh to try again.')
    : error.value === 429 && (current.value === 'sample' || current.value === 'free_sample')
      ? text(
          '今日样刊发送额度已用完，请稍后再试。',
          'The daily sample limit was reached. Try again later.',
        )
      : message(
          current.value === 'pause'
            ? text('请填写未来的恢复日期。', 'Choose a future date to resume.')
            : text('请检查填写的内容。', 'Check your details and try again.'),
        ),
)
const paused = computed(() => reader.value?.status === 'paused')

async function control(action: typeof current.value) {
  current.value = action
  const fields =
    action === 'preferences' || action === 'sample'
      ? prefs.value
      : action === 'pause' && duration.value === 'custom'
        ? { until: until.value }
        : action === 'pause' && duration.value !== 'manual'
          ? { days: Number(duration.value) }
          : {}
  const account = props.session
  if (account && (action === 'free_sample' || action === 'sample' || action === 'preferences')) {
    await enroll(
      account,
      action === 'free_sample' ? 'sample' : (account.membership?.plan ?? 'sample'),
      en.value,
    )
  }
  const data = account
    ? await accountRequest<Reader>('manage', { action, ...fields }, account.account_id)
    : await pressRequest<Reader>('manage', { token: props.token, action, ...fields })
  if (account) {
    data.billing_enabled = account.billing_enabled
    updateAccount(account.account_id, {
      reader: data,
      mail_status: data.status,
      sample_claimed: !!data.sample_claimed,
    })
  }
  reader.value = { ...data, plan: data.plan ?? reader.value?.plan }
  prefs.value = preferences(data)
  unsubscribed.value = !account && data.status === 'unsubscribed' && !data.billing_only
  if (account && action === 'unsubscribe') removing.value = false
}

function reactivate() {
  const account = props.session
  if (!account) return
  current.value = 'view'
  void run(async () => {
    await enroll(account, account.membership?.plan ?? 'sample', en.value)
    await control('view')
  })
}

function inspect() {
  void run(async () => {
    if (props.page === 'manage') return control('view')
    info.value = await pressRequest<Inspection>('inspect', {
      token: props.token,
      purpose: props.page,
    })
    if (paid.value) void load()
    comment.value = info.value.comment ?? ''
    rating.value =
      info.value.rating ?? (/^[123]$/.test(props.selection) ? Number(props.selection) : undefined)
  })
}
function restore(event: PageTransitionEvent) {
  if (event.persisted && props.page === 'confirm' && location.hash.startsWith('#live/manage/'))
    emit('manage')
}
onBeforeUnmount(() => window.removeEventListener('pageshow', restore))
onMounted(() => {
  window.addEventListener('pageshow', restore)
  root.value?.focus({ preventScroll: true })
  if (!initial.value && !reader.value) inspect()
  const draft = props.draft
  if (draft && props.section === 'mail') {
    emit('saveDraft')
    if (
      draft.owner !== props.session?.reader_key ||
      !entitled.value ||
      !reader.value ||
      reader.value.suppressed
    )
      return
    prefs.value = { ...prefs.value, ...draft.changes }
    if (draft.submitted && reader.value.status === draft.status && draft.status !== 'unsubscribed')
      change('preferences')
  }
})

function confirm() {
  void run(async () => {
    const result = await pressRequest<{ manage: string; plan?: Offer; sample_queued?: boolean }>(
      'confirm',
      { token: props.token },
    )
    if (!root.value?.isConnected || location.hash !== '#live/confirm/' + props.token) return
    const path = '#live/manage/' + result.manage
    history.replaceState(history.state, '', path)
    if (paidPlan(result.plan)) {
      try {
        await openCheckout(
          result.manage,
          result.plan,
          () => !!root.value?.isConnected && location.hash === path,
          undefined,
          en.value ? 'en' : 'zh',
        )
      } catch {
        // This confirmation is spent. Check the saved order, including any
        // existing membership, instead of submitting the link a second time.
        if (root.value?.isConnected && location.hash === path) emit('manage')
      }
      return
    }
    sampleQueued.value = result.sample_queued
    confirmed.value = result.manage
  })
}
function stop() {
  void run(async () => {
    await pressRequest('unsubscribe', { token: props.token })
    unsubscribed.value = true
  })
}
function rate() {
  void run(async () => {
    saved.value = false
    await pressRequest('feedback', {
      token: props.token,
      rating: rating.value,
      comment: comment.value,
    })
    saved.value = true
  })
}
function change(action: typeof current.value) {
  void run(async () => {
    await control(action)
    await nextTick()
    if (pilot) return
    field.value?.focus({ preventScroll: true })
    field.value?.scrollIntoView({ block: 'nearest' })
  })
}
</script>

<template>
  <main
    ref="root"
    class="press-view press-live membership"
    tabindex="-1"
    :data-page="page"
    :lang="en ? 'en' : 'zh-CN'"
    @keydown.esc.stop="emit('close')"
  >
    <header v-if="!session" class="row spread">
      <h2 class="title">
        <button :aria-label="text('返回上一页', 'Go back')" @click="emit('close')">
          <img width="21" height="21" src="./press/imgArrowLeft.svg" alt="" />
        </button>
        {{ heading }}
      </h2>
      <nav class="row caption">
        <button @click="emit('navigate', '/read')">{{ text('最新一期', 'Latest issue') }}</button>
        <button
          v-if="pilot && page === 'subscribe'"
          class="accent"
          data-action="existing-member"
          @click="emit('navigate', '/manage')"
        >
          {{ text('管理订阅', 'Manage') }}
        </button>
        <button v-else @click="emit('navigate', '/archive')">
          {{ text('历史刊物', 'Archive') }}
        </button>
      </nav>
    </header>
    <SubscriptionForm
      v-if="initial"
      :latest="latest"
      :recover="page === 'manage'"
      @navigate="emit('navigate', $event)"
      @retry="emit('retry')"
    />
    <section v-else-if="unsubscribed" class="account" role="status">
      <h1 class="headline">{{ text('已退订早晚刊邮件', 'You’re unsubscribed') }}</h1>
      <p>
        {{
          text(
            '之后的新刊将不再发送到这个邮箱。重新订阅时需要再次确认邮箱。',
            'You won’t receive future issues. To subscribe again, confirm your email once more.',
          )
        }}
      </p>
      <button class="accent" data-action="resubscribe" @click="emit('navigate', '/subscribe')">
        {{ text('重新订阅 →', 'Subscribe again →') }}
      </button>
      <button
        v-if="reader?.billing_enabled || info?.billing_enabled"
        class="accent"
        data-action="billing-recover"
        @click="emit('navigate', '/manage')"
      >
        {{ text('登录管理 Pro 测试会员', 'Sign in to manage your Pro test membership') }}
      </button>
    </section>
    <section v-else-if="confirmed && pilot" class="account" role="status">
      <h1 class="headline">
        {{
          sampleQueued
            ? text('样刊已安排发送', 'Your sample is queued')
            : text('邮箱已确认', 'Email verified')
        }}
      </h1>
      <p>
        {{
          sampleQueued
            ? text(
                '请留意收件箱。每个邮箱限领一期，不会自动续订。',
                'Check your inbox for your one sample. There is no automatic renewal.',
              )
            : text(
                '本次未安排新的样刊。每个邮箱限领一期，你可以直接在线阅读。',
                'No new copy was scheduled. Each address can receive one issue. Read online anytime.',
              )
        }}
      </p>
      <div class="row">
        <button class="primary" data-action="read-sample" @click="emit('navigate', '/read')">
          {{ text('阅读最新一期 →', 'Read latest →') }}
        </button>
        <button class="accent" @click="emit('manage')">
          {{ text('查看订阅状态', 'View subscription status') }}
        </button>
      </div>
    </section>
    <section v-else-if="confirmed" class="account" role="status">
      <h1 class="headline">{{ text('已确认订阅', 'Subscription confirmed') }}</h1>
      <p>
        {{
          text(
            '我们会安排最近一期符合偏好的刊物。若暂无匹配刊物，将从下一期开始。',
            'We’ll queue the latest matching edition if available. Otherwise, look for the next issue.',
          )
        }}
      </p>
      <div class="row">
        <a
          class="primary"
          data-action="manage"
          @click.prevent="emit('manage')"
          :href="'#live/manage/' + confirmed"
          >{{ text('管理订阅', 'Manage subscription') }} →</a
        >
        <button class="accent" @click="emit('navigate', '/read')">
          {{ text('阅读最新一期', 'Read latest') }}
        </button>
      </div>
    </section>
    <section v-else-if="error === 410" class="account" role="alert">
      <h1 class="headline">{{ text('此链接已失效', 'This link is no longer valid') }}</h1>
      <p>
        {{
          text(
            '链接可能已过期或使用过。请打开最新邮件，或重新申请。',
            'The link may have expired or already been used. Check your newest email or request another link.',
          )
        }}
      </p>
      <div class="row">
        <button class="primary" @click="emit('navigate', '/manage')">
          {{
            pilot
              ? text('登录管理订阅', 'Sign in to manage your subscription')
              : text('获取管理链接', 'Request a management link')
          }}
        </button>
        <button class="accent" @click="emit('navigate', '/subscribe')">
          {{ text('重新订阅', 'Subscribe again') }}
        </button>
      </div>
    </section>
    <section v-else-if="!reader && !info" class="state">
      <p v-if="busy || error === null" role="status">
        {{ text('正在读取订阅信息…', 'Loading subscription…') }}
      </p>
      <template v-else>
        <p role="alert">{{ feedbackError }}</p>
        <button @click="inspect">{{ text('重试', 'Retry') }}</button>
      </template>
    </section>
    <section
      v-else-if="!session && reader?.billing_only && reader.billing_enabled === true"
      class="account"
    >
      <h1 class="title">{{ reader.email }}</h1>
      <p>{{ text('已退订早晚刊邮件', 'You’re unsubscribed from HotDay emails') }}</p>
      <button class="accent" data-action="resubscribe" @click="emit('navigate', '/subscribe')">
        {{ text('重新订阅邮件 →', 'Subscribe to emails again →') }}
      </button>
      <ReaderBilling :key="token" :token="token" billing-only />
    </section>
    <div
      v-else-if="reader"
      class="management"
      :class="{ gate: !showSettings && !session, single: !!session }"
      :aria-busy="busy"
    >
      <section v-if="section !== 'mail'" class="record">
        <template v-if="!pilot">
          <p class="accent" ref="field" tabindex="-1" role="status">
            {{
              reader.suppressed
                ? text('投递已停止', 'Delivery stopped')
                : paused
                  ? text('已暂停', 'Paused')
                  : text('订阅中', 'Active')
            }}
            <span v-if="current === 'preferences' && !busy && error === null">
              · {{ text('偏好已保存', 'Preferences saved') }}</span
            >
          </p>
          <h1>{{ reader.email }}</h1>
          <p>{{ description(reader) }}</p>
          <p class="caption" v-if="paused">
            {{
              reader.paused_until
                ? text('恢复时间（北京时间）', 'Resumes (Beijing time)') +
                  ' · ' +
                  date(reader.paused_until, true)
                : text('等待手动恢复', 'Paused until you resume')
            }}
          </p>
          <p v-if="reader.suppressed" class="caption">
            {{
              text(
                '此邮箱曾退信或投诉，现已停止投递。',
                'Sending has stopped following a bounce or complaint.',
              )
            }}
          </p>
          <dl>
            <dt>{{ text('首次订阅', 'First subscribed') }}</dt>
            <dd>{{ reader.confirmed_at ? date(reader.confirmed_at) : '—' }}</dd>
            <dt>{{ text('最近收刊', 'Last received') }}</dt>
            <dd>{{ reader.last_issue ? '№ ' + reader.last_issue : '—' }}</dd>
            <dt>{{ text('发送服务已受理', 'Accepted by sender') }}</dt>
            <dd>{{ reader.submitted }}</dd>
            <dt>{{ text('对方服务器已接收', 'Received by mail server') }}</dt>
            <dd>{{ reader.received }}</dd>
          </dl>
          <p class="caption">
            {{
              text(
                '收刊次数按邮箱服务器回执统计，不代表已经阅读。',
                'Received totals use mail server receipts. They do not track opens.',
              )
            }}
          </p>
        </template>
        <template v-else>
          <p v-if="!session" class="caption identity">{{ reader.email }}</p>
          <ReaderBilling
            v-if="reader.billing_enabled"
            :key="token"
            :token="token"
            :plan="plan ?? reader.plan"
            :session="session"
            @preview="emit('navigate', '/read')"
            @scroll-top="emit('scrollTop')"
            @plan-change="emit('planChange', $event)"
            :claimed="reader.sample_claimed"
            :returning="selection"
            :sending="busy"
            :can-receive="!reader.suppressed && !paused"
            @entitled="entitled = $event"
            @sample="change('free_sample')"
          />
          <p v-else>
            {{
              text(
                '会员服务暂不可用，请稍后再试。',
                'Membership is unavailable right now. Please try again later.',
              )
            }}
          </p>
          <p v-if="session && reader.status === 'unsubscribed' && !entitled" role="status">
            {{ text('已停止收刊。', 'Email delivery is off.') }}
          </p>
          <p v-if="session && current === 'view' && error !== null" role="alert">
            {{ feedbackError }}
          </p>
          <p v-if="reader.suppressed" role="status">
            {{ text('此邮箱已停止投递。', 'Delivery is disabled for this address.') }}
          </p>
          <p v-if="current === 'free_sample' && !busy" class="sample-result" role="status">
            {{
              error !== null
                ? feedbackError
                : reader.sample_queued
                  ? text('样刊已安排发送。', 'Your sample is queued.')
                  : text('未安排新的样刊。', 'No new sample was scheduled.')
            }}
          </p>
        </template>
      </section>
      <section v-if="!session || section === 'mail'" class="controls">
        <template v-if="session">
          <div class="mail-line">
            <h2 class="title">{{ text('早晚刊邮件', 'Edition emails') }}</h2>
            <button
              v-if="!reader.suppressed && reader.status !== 'pending'"
              class="mail-switch"
              role="switch"
              :aria-label="text('接收早晚刊邮件', 'Receive edition emails')"
              :aria-checked="reader.status === 'active'"
              :disabled="busy"
              :data-action="
                reader.status === 'active' ? 'unsubscribe' : paused ? 'resume' : 'reactivate'
              "
              @click="
                reader.status === 'active'
                  ? (removing = !removing)
                  : paused
                    ? change('resume')
                    : reactivate()
              "
            >
              {{
                reader.status === 'active'
                  ? text('已开启', 'On')
                  : paused
                    ? text('已暂停', 'Paused')
                    : text('已关闭', 'Off')
              }}<span aria-hidden="true"></span>
            </button>
            <span v-else class="caption">{{
              reader.suppressed ? text('已停止投递', 'Disabled') : text('未开启', 'Off')
            }}</span>
          </div>
          <p
            class="caption delivery-note"
            v-if="!showSettings && reader.status !== 'unsubscribed' && !reader.suppressed"
          >
            {{
              reader.sample_claimed
                ? text(
                    '已领取样刊。每个邮箱限领一期。',
                    'You’ve already claimed your one demo issue.',
                  )
                : text(
                    '每个邮箱可免费领取一期样刊。开通 Pro 后可选择刊次和邮件形式。',
                    'Get one free sample per address. Choose an edition and format with Pro.',
                  )
            }}
          </p>
          <p v-if="reader.suppressed" class="caption delivery-note">
            {{
              text(
                '此邮箱已停止投递，仍可在线阅读。',
                'Delivery is disabled. You can still read online.',
              )
            }}
          </p>
          <p v-if="current === 'view' && error !== null" role="alert">{{ feedbackError }}</p>
          <div v-if="removing" class="mail-confirm" @keydown.esc.stop="removing = false">
            <p>
              {{
                text(
                  '关闭后将不再接收早晚刊邮件。会员和自动续费不受影响。',
                  'Stop edition emails? Membership and renewal stay unchanged.',
                )
              }}
            </p>
            <div class="action-row">
              <button
                class="secondary"
                :disabled="busy"
                :aria-busy="busy && current === 'unsubscribe'"
                data-action="confirm-unsubscribe"
                @click="change('unsubscribe')"
              >
                {{ text('仅关闭邮件', 'Turn off emails') }}
              </button>
              <button :disabled="busy" @click="removing = false">{{ text('返回', 'Back') }}</button>
            </div>
            <p v-if="error !== null && current === 'unsubscribe'" role="alert" class="accent">
              {{ feedbackError }}
            </p>
          </div>
          <p v-if="error !== null && current === 'resume'" role="alert" class="accent">
            {{ feedbackError }}
          </p>
          <p v-if="reader.status === 'unsubscribed'" class="caption delivery-note">
            {{
              text(
                '早晚刊邮件已关闭。仍可在线阅读，也可以随时重新开启。',
                'Emails are off. Read online or turn delivery back on anytime.',
              )
            }}
          </p>
        </template>
        <template
          v-if="
            showSettings && !(session && (reader.status === 'unsubscribed' || reader.suppressed))
          "
        >
          <template v-if="pilot">
            <h2 v-if="!session" class="title">{{ text('收刊偏好', 'Email preferences') }}</h2>
            <p class="caption delivery-note">
              {{
                reader.sample_claimed
                  ? text(
                      '已领取样刊。Demo 不会每日发刊，更改偏好也不会重复寄送。',
                      'Sample claimed. The demo sends no daily emails or repeat copies.',
                    )
                  : text(
                      'Demo 每个邮箱只寄一期样刊，不会每天发送。',
                      'The demo sends one sample per address. No daily emails.',
                    )
              }}
            </p>
          </template>
          <form @submit.prevent="change('preferences')" @change="current = 'view'">
            <fieldset :disabled="busy" class="fields">
              <ReaderPreferences v-model="prefs" />
              <div class="action-row">
                <button
                  v-if="pilot && !reader.sample_claimed && !paused && !reader.suppressed"
                  type="button"
                  class="primary"
                  data-action="claim-sample"
                  :aria-busy="busy && current === 'sample'"
                  @click="change('sample')"
                >
                  {{ text('领取样刊', 'Get sample') }}
                </button>
                <button
                  type="submit"
                  :class="
                    !pilot || reader.sample_claimed || paused || reader.suppressed
                      ? 'primary'
                      : 'secondary'
                  "
                  data-action="preferences"
                  :aria-busy="busy && current === 'preferences'"
                >
                  {{
                    session?.mail_status === 'pending'
                      ? text('开启邮件并保存', 'Enable and save')
                      : current === 'preferences' && error === null && !busy
                        ? text('偏好已保存', 'Saved')
                        : text('保存偏好', 'Save preferences')
                  }}
                </button>
              </div>

              <p v-if="current === 'sample' && !busy" role="status">
                {{
                  error !== null
                    ? feedbackError
                    : reader.sample_queued
                      ? text(
                          '样刊已安排发送，请留意收件箱。',
                          'Your sample is queued. Check your inbox.',
                        )
                      : text(
                          '未安排新的样刊，请检查是否已有样刊或更换刊次。',
                          'No new sample was scheduled. Check for an earlier copy or try another edition.',
                        )
                }}
              </p>
              <p v-if="error !== null && current === 'preferences'" role="alert" class="accent">
                {{ feedbackError }}
              </p>
            </fieldset>
          </form>
          <form
            v-if="!session && !reader.suppressed && (!pilot || paused)"
            @submit.prevent="change(paused ? 'resume' : 'pause')"
          >
            <fieldset :disabled="busy" class="fields">
              <legend>
                {{
                  paused ? text('恢复收刊', 'Resume delivery') : text('暂停收刊', 'Pause delivery')
                }}
              </legend>
              <p v-if="!pilot" class="caption">
                {{
                  text(
                    '恢复后只接收新刊，暂停期间的刊物可以在历史刊物中阅读。',
                    'Only new issues will arrive after resuming. Find missed editions in the archive.',
                  )
                }}
              </p>
              <div class="row">
                <template v-if="!paused">
                  <select
                    v-model="duration"
                    name="duration"
                    :aria-label="text('暂停期限', 'Pause duration')"
                  >
                    <option value="7">{{ text('7 天', '7 days') }}</option>
                    <option value="30">{{ text('30 天', '30 days') }}</option>
                    <option value="custom">{{ text('指定恢复日期', 'Pick a date') }}</option>
                    <option value="manual">{{ text('直到手动恢复', 'Until I resume') }}</option>
                  </select>
                  <label v-if="duration === 'custom'" class="caption"
                    >{{ text('北京时间零点恢复', 'Resume at midnight in Beijing') }}
                    <input v-model="until" name="until" type="date" required />
                  </label>
                </template>
                <button type="submit" class="accent" :data-action="paused ? 'resume' : 'pause'">
                  {{ paused ? text('立即恢复', 'Resume now') : text('确认暂停', 'Pause now') }}
                </button>
              </div>
              <p
                v-if="error !== null && (current === 'pause' || current === 'resume')"
                role="alert"
                class="accent"
              >
                {{ feedbackError }}
              </p>
            </fieldset>
          </form>
        </template>
        <div v-if="!session" class="cancel">
          <button
            v-if="!removing"
            :disabled="busy"
            class="accent"
            data-action="unsubscribe"
            @click="removing = true"
          >
            {{
              reader.billing_enabled
                ? text('退订全部邮件', 'Unsubscribe from all emails')
                : text('全部退订', 'Unsubscribe from all')
            }}
          </button>
          <template v-else>
            <p>{{ text('确定停止接收全部早晚刊？', 'Stop receiving all editions?') }}</p>
            <p v-if="reader.billing_enabled" class="caption">
              {{
                text(
                  '退订邮件不会取消 Pro 测试会员的自动续订。',
                  'Unsubscribing from emails leaves Pro test renewal unchanged.',
                )
              }}
            </p>
            <div class="row">
              <button
                class="accent"
                :disabled="busy"
                data-action="confirm-unsubscribe"
                @click="change('unsubscribe')"
              >
                {{ text('确认退订', 'Confirm unsubscribe') }}
              </button>
              <button :disabled="busy" @click="removing = false">
                {{ text('保留订阅', 'Stay subscribed') }}
              </button>
            </div>
            <p v-if="error !== null && current === 'unsubscribe'" role="alert" class="accent">
              {{ feedbackError }}
            </p>
          </template>
        </div>
        <p v-if="busy && !session" role="status">{{ text('正在保存…', 'Saving…') }}</p>
      </section>
    </div>
    <section v-else-if="info" class="account" :aria-busy="busy">
      <p class="accent">{{ info.email }}</p>
      <template v-if="page === 'confirm'">
        <template v-if="paid && info.plan">
          <h1 class="headline">{{ name(info.plan) }}</h1>
          <p>
            {{
              text(
                '验证此邮箱并使用 Stripe 测试卡付款。之后按所选周期模拟续订，不会实际扣款。',
                'Verify this address and pay with a Stripe test card. Renewals are simulated. No real charges.',
              )
            }}
          </p>
          <TestCard :claimed="info.sample_claimed" />
          <p v-if="unavailable" role="alert">
            {{ text('暂时无法核对价格。', 'Cannot verify the price.') }}
            <button class="accent" @click="load">{{ text('重试', 'Retry') }}</button>
          </p>
          <button
            class="primary"
            :disabled="busy || !prices"
            data-action="confirm"
            @click="confirm"
          >
            {{
              busy
                ? text('正在前往付款…', 'Opening checkout…')
                : text('验证并前往测试付款 →', 'Verify and go to checkout →')
            }}
          </button>
        </template>
        <template v-else>
          <h1 class="headline">
            {{
              pilot
                ? text('领取免费样刊', 'Get your free sample')
                : text('确认订阅全球早晚刊', 'Confirm your subscription')
            }}
          </h1>
          <p v-if="pilot">
            {{
              text(
                '每个邮箱可领取一期，含正文和 PDF 下载链接。无需付款。',
                'One issue per address with a PDF link. No payment required.',
              )
            }}
          </p>
          <template v-else>
            <p>{{ description(info) }}</p>
            <p class="caption">
              {{
                text(
                  '点击下方按钮后才会开始接收刊物。',
                  'You’ll only receive editions after confirming below.',
                )
              }}
            </p>
          </template>
          <button class="primary" :disabled="busy" data-action="confirm" @click="confirm">
            {{
              pilot
                ? text('确认领取样刊', 'Confirm sample')
                : text('确认订阅', 'Confirm subscription')
            }}
            →
          </button>
        </template>
      </template>
      <template v-if="page === 'unsubscribe'">
        <h1 class="headline">{{ text('退订全球早晚刊？', 'Unsubscribe from HotDay?') }}</h1>
        <p>
          {{
            text(
              '退订后，这个邮箱将不再接收新的早刊和晚刊。',
              'This address will stop receiving morning and evening editions.',
            )
          }}
        </p>
        <p v-if="info.billing_enabled" class="caption">
          {{
            text(
              '退订邮件不会取消 Pro 测试会员的自动续订。',
              'Unsubscribing from emails leaves Pro test renewal unchanged.',
            )
          }}
        </p>
        <button class="primary" :disabled="busy" data-action="unsubscribe" @click="stop">
          {{ text('确认退订', 'Confirm unsubscribe') }}
        </button>
      </template>
      <form v-if="page === 'feedback'" @submit.prevent="rate" @input="saved = false">
        <fieldset class="fields" :disabled="busy">
          <legend class="headline">
            {{ text('这期内容对你有帮助吗？', 'Was this issue helpful?') }}
          </legend>
          <a
            class="caption"
            :href="'#live/issue/' + info.issue_id"
            @click.prevent="emit('navigate', '/issue/' + info.issue_id)"
            >{{ text('回看本期 →', 'Read this issue →') }}</a
          >
          <div class="row">
            <label v-for="(name, i) in options" :key="i" class="rating">
              <input type="radio" v-model="rating" name="rating" :value="3 - i" required />
              {{ name }}
            </label>
          </div>
          <label
            >{{ text('补充意见（选填）', 'Comments (optional)') }}
            <textarea v-model="comment" rows="4" name="comment" maxlength="1000" />
          </label>
          <button class="primary" type="submit" data-action="feedback">
            {{ text('提交评价', 'Submit rating') }}
          </button>
          <p v-if="saved" class="accent" role="status">
            {{
              text(
                '评价已保存，谢谢！你仍可以修改。',
                'Rating saved. Thank you! You can still update it.',
              )
            }}
          </p>
        </fieldset>
      </form>
      <p v-if="busy" role="status">{{ text('正在提交…', 'Submitting…') }}</p>
      <p v-else-if="error !== null" role="alert" class="accent">{{ feedbackError }}</p>
    </section>
  </main>
</template>

<style>
.membership button[aria-busy='true'] {
  position: relative;
  color: transparent;
  text-decoration: none;
}
.membership button[aria-busy='true']::after {
  content: '';
  position: absolute;
  inset: 0;
  margin: auto;
  width: 16px;
  height: 16px;
  border: 2px solid var(--ink);
  border-right-color: transparent;
  border-radius: 50%;
  animation: account-progress 0.8s linear infinite;
}
.membership .primary[aria-busy='true']::after {
  border-color: var(--paper);
  border-right-color: transparent;
}
@keyframes account-progress {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .membership button[aria-busy='true']::after {
    animation: none;
  }
}
.mail-line,
.mail-switch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.mail-switch {
  font-size: var(--text-meta);
  color: var(--muted);
  min-height: 40px;
  margin-block: -4px;
}
.mail-switch span {
  width: 40px;
  height: 24px;
  background: #78746d;
  border-radius: 14px;
  padding: 3px;
}
.mail-switch span::after {
  content: '';
  display: block;
  background: white;
  width: 18px;
  height: 18px;
  border-radius: 50%;
}
.mail-switch[aria-checked='true'] span {
  background: var(--accent);
}
.mail-switch[aria-checked='true'] span::after {
  transform: translateX(16px);
}
.mail-confirm {
  font-size: var(--text-meta);
  margin-block: 12px;
  padding: 14px 0;
  border-block: 1px solid var(--rule);
}
.membership .sample-result {
  margin-top: 12px;
}
.membership > header {
  margin-bottom: 28px;
}
.membership .account,
.membership .fields {
  display: grid;
  justify-items: start;
  align-content: start;
  gap: 20px;
}
.membership .account {
  margin: clamp(36px, 6vw, 88px) auto 0;
  padding-top: 28px;
  border-top: 2px solid var(--ink);
  max-width: 600px;
}
.membership .fields > :where(label, fieldset) {
  width: 100%;
}
.membership .fields,
.membership fieldset,
.membership form,
.membership label,
.membership input {
  min-width: 0;
  max-width: 100%;
}
.membership .fields > legend {
  margin-bottom: 14px;
}
.membership :where(select, textarea, input:not([type='radio'], [type='checkbox'])) {
  background: var(--paper);
  color: var(--ink);
  padding: 9px 12px;
  border: 1px solid var(--grey);
  border-radius: 4px;
  min-height: 44px;
  font: inherit;
  font-size: 16px;
}
.membership :where(textarea, input:not([type='radio'], [type='checkbox'])) {
  display: block;
  width: 100%;
  margin-top: 6px;
}
.membership :is(input[type='radio'], input[type='checkbox']) {
  width: 17px;
  height: 17px;
  flex-shrink: 0;
  accent-color: var(--accent);
}
.membership .management {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  gap: 26px 40px;
}
.membership .management.single {
  display: block;
}
.membership .management.gate {
  display: block;
  max-width: 820px;
  margin: 44px auto 0;
}
.membership .gate .controls {
  margin-top: 28px;
  padding-top: 12px;
  border-top: 1px solid var(--rule);
}
.membership .gate .cancel > button {
  color: var(--muted);
  font-size: var(--text-meta);
}
.membership .identity {
  margin-bottom: 12px;
}
.membership .controls .title {
  line-height: 32px;
}
.membership .delivery-note {
  margin: 10px 0 18px;
}
.membership .record [role='status'] {
  scroll-margin-top: calc(var(--header-height) + 24px);
}
.membership .record h1 {
  font: 700 clamp(24px, 2vw, 30px) / 1.4 var(--serif);
  color: var(--headline);
  margin: 8px 0;
}
.membership .record > dl {
  display: grid;
  gap: 12px 18px;
  grid-template-columns: 1fr auto;
  padding-block: 22px;
  margin-block: 22px 12px;
  border-block: 1px solid var(--rule);
}
.membership .record dd {
  text-align: right;
}
.membership .record dt {
  color: var(--muted);
}
.membership .controls > form:not(:last-child) {
  padding-bottom: 18px;
  border-bottom: 1px solid var(--rule);
  margin-bottom: 12px;
}
.membership .controls legend {
  font-weight: 500;
}
.membership .cancel button,
.membership .rating {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  gap: 6px;
}
.membership [tabindex='-1']:focus {
  outline: none;
}
@media (max-width: 900px) {
  .membership .management {
    grid-template-columns: minmax(0, 1fr);
  }
  .membership .management:not(.gate, .single) .controls {
    border-top: 1px solid var(--rule);
    padding-top: 20px;
  }
  .membership > header {
    margin-bottom: 22px;
  }
}
</style>
