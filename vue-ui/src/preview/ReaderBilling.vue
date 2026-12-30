<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { pressRequest, statusCode, useIssueText, useReaderTask } from './newsletter'
import { useReaderText } from './readerText'

const props = defineProps<{ token: string; billingOnly?: boolean }>()
const { text } = useReaderText()
const { date } = useIssueText()
const { busy, error, run } = useReaderTask()
const plans = ['month', 'year'] as const
type Plan = (typeof plans)[number]
const labels = computed(() => ({
  free: text('免费版', 'Free'),
  trialing: text('试用中', 'Trial'),
  active: text('会员有效', 'Active'),
  past_due: text('测试付款逾期', 'Test payment overdue'),
  canceled: text('已取消', 'Canceled'),
  incomplete: text('测试付款未完成', 'Test payment incomplete'),
  unpaid: text('测试付款失败', 'Test payment failed'),
  paused: text('会员已暂停', 'Membership paused'),
  incomplete_expired: text('测试付款已过期', 'Test checkout expired'),
}))
interface Membership {
  tier: 'free' | 'pro'
  status: keyof typeof labels.value
  plan: Plan | null
  period_end: string | null
  cancel_at_period_end: boolean
  trial_days: number
  prices: Record<Plan, number>
  pending: Plan | null
}
const member = ref<Membership>()
const choice = ref<Plan>('month')
const confirming = ref(false)
const renewalButton = ref<HTMLButtonElement>()
const confirmButton = ref<HTMLButtonElement>()
const conflict = ref(false)
const checkoutLink = ref('')
const canChoose = computed(() =>
  ['free', 'canceled', 'incomplete_expired'].includes(member.value?.status ?? ''),
)
const canRenew = computed(() =>
  ['active', 'trialing', 'past_due', 'unpaid'].includes(member.value?.status ?? ''),
)

function price(plan: Plan) {
  const amount = '$' + ((member.value?.prices[plan] ?? 0) / 100).toFixed(2)
  return amount + (plan === 'month' ? text(' / 月', ' / month') : text(' / 年', ' / year'))
}

async function confirmRenewal(show: boolean) {
  confirming.value = show
  await nextTick()
  const target = show ? confirmButton : renewalButton
  target.value?.focus()
}

async function request<T>(path: string, fields: object = {}) {
  return pressRequest<T>('billing/' + path, { token: props.token, ...fields })
}

function update(action: 'status' | 'checkout' | 'abandon' | 'renewal') {
  void run(async () => {
    conflict.value = false
    confirming.value = false
    checkoutLink.value = ''
    try {
      if (action === 'checkout') return await checkout()
      const fields =
        action === 'renewal' ? { cancel_at_period_end: !member.value?.cancel_at_period_end } : {}
      member.value = await request<Membership>(action, fields)
    } catch (err) {
      if (statusCode(err) !== 409 || action === 'status') throw err
      member.value = await request<Membership>('status')
      conflict.value = true
    }
  })
}

async function checkout() {
  if (!member.value || props.billingOnly) return
  const plan = member.value.pending ?? choice.value
  // Open during the click, before waiting for the API. Never give Stripe an opener.
  const tab = window.open('about:blank', '_blank')
  try {
    if (tab) {
      tab.opener = null
      tab.document.body.textContent = text(
        '正在打开 Stripe 测试页…',
        'Opening Stripe test checkout…',
      )
    }
    const result = await request<{ url: string }>('checkout', { plan })
    const url = new URL(result.url)
    if (
      url.protocol !== 'https:' ||
      url.host !== 'checkout.stripe.com' ||
      url.username ||
      url.password
    )
      throw new Error('Unexpected checkout address')
    member.value.pending = plan
    if (tab && !tab.closed) tab.location.replace(url.href)
    else checkoutLink.value = url.href
  } catch (err) {
    tab?.close()
    throw err
  }
}

function onReturn() {
  if (!document.hidden && member.value?.pending && !confirming.value) update('status')
}
onMounted(() => {
  update('status')
  window.addEventListener('focus', onReturn)
  document.addEventListener('visibilitychange', onReturn)
})
onBeforeUnmount(() => {
  window.removeEventListener('focus', onReturn)
  document.removeEventListener('visibilitychange', onReturn)
})
</script>

<template>
  <section
    class="billing"
    data-billing
    :data-status="member?.status"
    :data-tier="member?.tier"
    :aria-busy="busy"
    aria-labelledby="membership-title"
  >
    <header class="row spread">
      <h2 id="membership-title" class="title">HotDay Pro</h2>
      <button
        class="caption"
        data-action="billing-refresh"
        :disabled="busy"
        @click="update('status')"
      >
        {{ text('刷新状态', 'Refresh status') }}
      </button>
    </header>
    <p class="caption">
      {{
        text(
          'Stripe 测试不扣款。请只用测试卡，勿填写真实支付资料。暂停或退订邮件不影响会员续订。',
          'No real charges in Stripe test mode. Use a test card and fictional payment details. Pausing or stopping emails won’t change renewal.',
        )
      }}
    </p>
    <p v-if="error !== null" class="accent" role="alert">
      <a v-if="error === 410" href="#live/manage">
        {{ text('链接已过期，重新获取管理链接 →', 'Link expired. Get a new management link →') }}
      </a>
      <template v-else>
        {{
          error === 429
            ? text('请求频繁，请稍后刷新。', 'Too many requests. Refresh later.')
            : text(
                '暂时无法确认会员状态，请刷新后再试。',
                'Couldn’t verify your membership. Refresh to retry.',
              )
        }}
      </template>
    </p>
    <p v-else-if="busy" role="status">{{ text('正在核对会员状态…', 'Checking membership…') }}</p>
    <p v-else-if="conflict" role="status">
      {{ text('会员状态有变化，已重新获取。', 'Membership changed. Details refreshed.') }}
    </p>
    <template v-if="member && error === null">
      <p role="status" class="row spread">
        <strong v-if="member.tier === 'free' && ['active', 'trialing'].includes(member.status)">
          {{ text('本期已结束，等待更新', 'Period ended, awaiting update') }}
        </strong>
        <strong v-else>{{ labels[member.status] }}</strong>
        <span v-if="member.plan && !canChoose">{{ price(member.plan) }}</span>
      </p>
      <template v-if="member.pending">
        <p>{{ text('待完成测试付款', 'Pending test checkout') }} · {{ price(member.pending) }}</p>
        <a
          v-if="checkoutLink"
          class="primary"
          :href="checkoutLink"
          target="_blank"
          rel="noopener noreferrer"
        >
          {{ text('打开 Stripe 测试页 ↗', 'Open Stripe test checkout ↗') }}
        </a>
        <div class="row">
          <button
            v-if="!billingOnly && !checkoutLink"
            class="primary"
            :disabled="busy"
            data-action="billing-checkout"
            @click="update('checkout')"
          >
            {{ text('继续测试付款 ↗', 'Continue test checkout ↗') }}
          </button>
          <button
            :disabled="busy"
            class="accent"
            data-action="billing-abandon"
            @click="update('abandon')"
          >
            {{ text('取消本次付款', 'Discard checkout') }}
          </button>
        </div>
      </template>
      <template v-else-if="canChoose && !billingOnly">
        <fieldset :disabled="busy">
          <legend>{{ text('选择测试方案', 'Choose a test plan') }}</legend>
          <label v-for="plan in plans" :key="plan">
            <input v-model="choice" type="radio" name="billing-plan" :value="plan" />
            {{ plan === 'month' ? text('月付', 'Monthly') : text('年付', 'Annual') }}
            <span>{{ price(plan) }}</span>
          </label>
        </fieldset>
        <p v-if="member.trial_days" class="caption">
          {{
            text(
              '先试用 ' + member.trial_days + ' 天，到期后按所选方案模拟续订。',
              'Start with a ' +
                member.trial_days +
                '-day trial. Test renewal follows your chosen plan.',
            )
          }}
        </p>
        <button
          class="primary"
          :disabled="busy"
          data-action="billing-checkout"
          @click="update('checkout')"
        >
          {{ text('前往 Stripe 测试付款 ↗', 'Open Stripe test checkout ↗') }}
        </button>
      </template>
      <template v-else-if="canRenew">
        <p>
          {{
            member.cancel_at_period_end
              ? text('已关闭自动续订', 'Auto-renewal off')
              : text('自动续订已开启', 'Auto-renewal on')
          }}
          <span v-if="member.period_end" class="caption">
            ·
            {{
              member.status === 'trialing'
                ? text('试用至', 'Trial ends')
                : text('本期至', 'Period ends')
            }}
            {{ date(member.period_end) }}
          </span>
        </p>
        <button
          v-if="!confirming"
          ref="renewalButton"
          class="accent"
          :disabled="busy"
          :data-action="member.cancel_at_period_end ? 'billing-resume' : 'billing-cancel'"
          @click="confirmRenewal(true)"
        >
          {{
            member.cancel_at_period_end
              ? text('恢复自动续订', 'Resume renewal')
              : text('取消自动续订', 'Cancel renewal')
          }}
        </button>
        <template v-else>
          <p role="status">
            {{
              member.cancel_at_period_end
                ? text('确定到期后继续按原方案模拟续订？', 'Resume test renewal on the same plan?')
                : text(
                    '确定本期结束后停止续订？邮件偏好将保持不变。',
                    'Stop renewal at the end of this period? Email preferences will stay the same.',
                  )
            }}
          </p>
          <div class="row" @keydown.esc.stop="confirmRenewal(false)">
            <button
              ref="confirmButton"
              class="primary"
              data-action="billing-confirm"
              @click="update('renewal')"
            >
              {{
                member.cancel_at_period_end
                  ? text('确认恢复', 'Confirm renewal')
                  : text('确认取消续订', 'Confirm cancellation')
              }}
            </button>
            <button data-action="billing-back" @click="confirmRenewal(false)">
              {{ text('保持现状', 'Keep current setting') }}
            </button>
          </div>
        </template>
      </template>
    </template>
  </section>
</template>

<style scoped>
.billing {
  display: grid;
  gap: 12px;
  width: 100%;
  margin-top: 24px;
  padding-top: 12px;
  border-top: 2px solid var(--ink);
  font-variant-numeric: tabular-nums;
}
.billing :is(button, a, label) {
  min-height: 44px;
  justify-self: start;
}
.billing label {
  width: 100%;
  display: flex;
  gap: 10px;
  align-items: center;
  border-bottom: 1px solid var(--rule);
  cursor: pointer;
}
.billing label span {
  margin-left: auto;
}
.billing label:has(:checked) {
  color: var(--accent);
  font-weight: 600;
}
</style>
