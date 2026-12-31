<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { pressRequest, statusCode, useReaderTask } from './newsletter'
import { useReaderText } from './readerText'
import {
  billingDate,
  billingPrice,
  endingMembership,
  openCheckout,
  paidPlan,
  type Offer,
  type Plan,
} from './checkout'
import { accountRequest, updateAccount, type Account, type Membership } from './readerAccount'
import SubscriptionPlans from './SubscriptionPlans.vue'
import TestCard from './TestCard.vue'

const props = defineProps<{
  token: string
  session?: Account
  billingOnly?: boolean
  plan?: Offer
  claimed?: boolean
  canReceive?: boolean
  returning?: string
  sending?: boolean
}>()
const emit = defineEmits<{
  entitled: [value: boolean]
  sample: []
  preview: []
  scrollTop: []
  planChange: [plan?: Offer]
}>()
const { text, en } = useReaderText()
const { busy: working, error, run } = useReaderTask()
const leaving = ref(false)
const operation = ref<'status' | 'checkout' | 'abandon' | 'renewal'>('status')
const busy = computed(() => working.value || leaving.value)
const labels = computed(() => ({
  free: text('尚未开通', 'No subscription'),
  trialing: text('免费试用中', 'Free trial'),
  active: text('已开通', 'Active'),
  past_due: text('测试付款逾期', 'Test payment overdue'),
  canceled: text('已到期', 'Ended'),
  incomplete: text('测试付款未完成', 'Test payment incomplete'),
  unpaid: text('测试付款失败', 'Test payment failed'),
  paused: text('会员已暂停', 'Membership paused'),
  incomplete_expired: text('测试付款已过期', 'Test checkout expired'),
}))
const member = ref<Membership | undefined>(props.session?.membership ?? undefined)
watch(
  () => props.session?.membership,
  (next) => {
    if (next && !busy.value) {
      if (next.cancel_at_period_end !== member.value?.cancel_at_period_end) confirming.value = false
      member.value = next
    }
  },
)
const choice = ref<Offer | undefined>(props.returning ? undefined : props.plan)
const confirming = ref(false)
const renewalButton = ref<HTMLButtonElement>()
const confirmButton = ref<HTMLButtonElement>()
const conflict = ref(false)
const changing = ref(false)
const canChoose = computed(() =>
  ['free', 'canceled', 'incomplete_expired'].includes(member.value?.status ?? ''),
)
const canRenew = computed(() =>
  ['active', 'trialing', 'past_due', 'unpaid'].includes(member.value?.status ?? ''),
)
const selected = computed(() => member.value?.pending ?? choice.value)
const mismatch = computed(
  () => !!member.value?.pending && !!choice.value && member.value.pending !== choice.value,
)
const allowSample = computed(() => props.canReceive && !props.claimed)
const trial = computed(() => member.value?.status === 'trialing')
const ending = computed(() => endingMembership(member.value, en.value))
const period = computed(() =>
  member.value?.period_end ? billingDate(member.value.period_end, en.value) : '',
)
const renewalPrompt = computed(() => {
  const m = member.value
  if (!m) return ''
  const end = m.tier === 'pro' && period.value
  if (m.cancel_at_period_end) {
    if (!m.plan) return text('确认恢复自动续费？', 'Resume auto-renewal?')
    const rate = price(m.plan)
    return end
      ? text(
          `确认恢复自动续费？从 ${end} 起模拟续费，${rate}。`,
          `Resume test renewal at ${rate} starting on ${end}?`,
        )
      : text(`确认恢复自动续费？模拟续费价格为${rate}。`, `Resume test renewal at ${rate}?`)
  }
  if (!end) return text('确认关闭自动续费？', 'Turn off auto-renewal?')
  return text(
    `关闭后，${trial.value ? '免费试用' : '会员权益'}保留至 ${end}，到期不再续费。`,
    `Turn off renewal? Your ${trial.value ? 'trial' : 'membership'} will end on ${end}.`,
  )
})
const receipt = ref(props.returning === 'success')
const verifyingReturn = ref(receipt.value)
const pending = computed(() => !!member.value?.pending)
let mounted = true
let refresh: number | undefined
let checks = 0
function price(plan: Plan) {
  return billingPrice(plan, member.value!.prices, en.value)
}
async function confirmRenewal(show: boolean) {
  confirming.value = show
  await nextTick()
  const target = show ? confirmButton : renewalButton
  target.value?.focus()
}
function request(path: string, fields: object = {}) {
  if (props.session)
    return accountRequest<Membership>('billing/' + path, fields, props.session.account_id)
  return pressRequest<Membership>('billing/' + path, { token: props.token, ...fields })
}
function storeStatus(next: Membership) {
  if (!mounted) return
  // A successful redirect alone never proves payment. Once Stripe has
  // confirmed that the old checkout is still open, it is safe to resume it.
  verifyingReturn.value = false
  member.value = next
  if (props.session) updateAccount(props.session.account_id, { membership: next })
  emit('entitled', next.tier === 'pro')
  if (props.returning && location.hash === '#live/manage/' + props.token + '/' + props.returning)
    history.replaceState(history.state, '', '#live/manage/' + props.token)
  if (props.returning === 'success' && next.pending && checks++ < 3)
    refresh = window.setTimeout(() => update('status'), 1800)
}
function update(action: typeof operation.value) {
  if (busy.value) return
  window.clearTimeout(refresh)
  operation.value = action
  void run(async () => {
    conflict.value = false
    try {
      if (action === 'checkout') {
        const plan = selected.value
        if (paidPlan(plan) && !props.billingOnly) {
          const account = props.session
          if (mounted) {
            await openCheckout(
              props.token,
              plan,
              () => mounted,
              account?.account_id,
              en.value ? 'en' : 'zh',
            )
            leaving.value = mounted
          }
        }
        return
      }
      const fields =
        action === 'renewal' ? { cancel_at_period_end: !member.value?.cancel_at_period_end } : {}
      const switchTo = mismatch.value ? choice.value : undefined
      storeStatus(await request(action, fields))
      confirming.value = false
      if (action !== 'status') receipt.value = false
      if (action === 'abandon') choose(switchTo)
    } catch (err) {
      if (statusCode(err) !== 409 || action === 'status') throw err
      confirming.value = false
      storeStatus(await request('status'))
      conflict.value = true
    }
  })
}
function choose(plan?: Offer) {
  choice.value = plan
  emit('planChange', plan)
  changing.value = !plan
  if (props.session) emit('scrollTop')
  else window.scrollTo(0, 0)
}
function restore(event: PageTransitionEvent) {
  if (event.persisted) {
    leaving.value = false
    update('status')
  }
}
onMounted(() => {
  // The login response already contains the local plan and prices. Only check
  // with Stripe if there is an order, a membership, or a return to reconcile.
  if (!member.value || member.value.pending || member.value.plan || props.returning)
    update('status')
  window.addEventListener('pageshow', restore)
})
onBeforeUnmount(() => {
  mounted = false
  window.clearTimeout(refresh)
  window.removeEventListener('pageshow', restore)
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
      <h2 id="membership-title" class="title">
        {{
          member?.tier === 'pro'
            ? (ending?.title ?? 'HotDay Pro')
            : billingOnly
              ? text('会员续订', 'Renewal')
              : paidPlan(selected) || mismatch
                ? text('确认订单', 'Review order')
                : !changing && (selected === 'sample' || claimed)
                  ? text('免费样刊', 'Free sample')
                  : text('订阅方案', 'Plans')
        }}
      </h2>
      <button
        class="caption"
        data-action="billing-refresh"
        :aria-busy="busy && operation === 'status'"
        :disabled="busy"
        @click="update('status')"
      >
        {{ text('刷新状态', 'Refresh') }}
      </button>
    </header>
    <p v-if="error !== null" class="accent" role="alert">
      <a v-if="error === 410" href="#live/manage">
        {{ text('链接已过期，登录管理订阅', 'Link expired. Sign in to manage your subscription') }}
      </a>
      <template v-else>
        {{
          error === 429
            ? text('请求频繁，请稍后刷新。', 'Too many requests. Refresh later.')
            : text(
                '暂时无法核对订单，请刷新状态后再试。',
                'Could not verify the order. Refresh and try again.',
              )
        }}
      </template>
    </p>
    <p v-else-if="busy && !member" role="status">
      {{ text('正在核对订单…', 'Checking your order…') }}
    </p>
    <p v-else-if="conflict" role="status">
      {{ text('订单状态有变化，已更新。', 'Your order has been updated.') }}
    </p>
    <template v-if="member && error !== 410">
      <p v-if="pending && verifyingReturn" role="status">
        {{
          text(
            '正在确认付款结果，请勿重复付款。如等待过久，请刷新状态。',
            'Confirming checkout. Do not pay again. Refresh if this takes a while.',
          )
        }}
      </p>
      <template v-else-if="canChoose && (!billingOnly || pending)">
        <template v-if="mismatch && member.pending && choice">
          <h3>{{ text('有一笔未完成的订单', 'An earlier checkout is still open') }}</h3>
          <p>{{ text('未付订单', 'Open order') }} · {{ price(member.pending) }}</p>
          <p>
            {{ text('本次选择', 'New selection') }} ·
            {{ paidPlan(choice) ? price(choice) : text('免费样刊', 'Free sample') }}
          </p>
          <div class="action-row">
            <button
              class="primary"
              :disabled="busy"
              data-action="billing-switch"
              :aria-busy="busy && operation === 'abandon'"
              @click="update('abandon')"
            >
              {{ text('放弃旧订单，继续新选择', 'Discard old order and continue') }}
            </button>
            <button
              class="secondary"
              :disabled="busy"
              data-action="keep-order"
              @click="choose(member.pending)"
            >
              {{ text('保留旧订单', 'Keep earlier order') }}
            </button>
          </div>
        </template>
        <template v-else-if="paidPlan(selected)">
          <div class="row spread plan-line">
            <span
              >HotDay Pro ·
              {{ selected === 'month' ? text('月付', 'Monthly') : text('年付', 'Annual') }}</span
            >
            <strong>{{ price(selected) }}</strong>
          </div>
          <p v-if="pending" role="status">
            {{
              text('尚未付款，会员未开通。', 'Payment pending. Your membership has not started.')
            }}
          </p>
          <p class="caption">
            {{
              text(
                '请使用 Stripe 测试卡。首次付款和自动续费均为模拟，不会真实扣款。',
                'Stripe simulates renewal. Use a test card only. No real charges.',
              )
            }}
          </p>
          <p v-if="session && !claimed && !billingOnly" class="caption">
            {{
              text(
                '开通后可在账户里领取一期样刊。',
                'Claim one sample in your account after checkout. Payment does not start delivery.',
              )
            }}
          </p>
          <TestCard v-if="!billingOnly" :claimed="claimed" />
          <div class="action-row">
            <button
              v-if="!billingOnly"
              class="primary"
              :disabled="busy"
              data-action="billing-checkout"
              :aria-busy="busy && operation === 'checkout'"
              :aria-label="
                busy && operation === 'checkout'
                  ? text('正在打开测试付款…', 'Opening test checkout…')
                  : undefined
              "
              @click="update('checkout')"
            >
              {{
                pending
                  ? text('继续测试付款', 'Continue checkout')
                  : text('前往测试付款', 'Go to checkout')
              }}
            </button>
            <button
              v-if="pending"
              :disabled="busy"
              class="secondary"
              data-action="billing-abandon"
              :aria-busy="busy && operation === 'abandon'"
              @click="update('abandon')"
            >
              {{ text('取消待付订单', 'Cancel pending order') }}
            </button>
            <button v-else class="secondary" :disabled="busy" @click="choose()">
              {{ text('更换方案', 'Change plan') }}
            </button>
          </div>
        </template>
        <template v-else-if="!changing && (selected === 'sample' || claimed)">
          <p>
            {{
              claimed
                ? text(
                    '这个邮箱已领取过样刊，每个邮箱限领一次。',
                    'This address has already claimed its one sample.',
                  )
                : allowSample
                  ? text(
                      '领取一期正文和 PDF 下载链接，无需付款。',
                      'Get one issue with a PDF link for free.',
                    )
                  : text('邮件已暂停，可直接在线阅读。', 'Delivery is paused. You can read online.')
            }}
          </p>
          <div class="action-row">
            <button
              v-if="allowSample"
              class="primary"
              data-action="claim-free"
              :disabled="sending"
              @click="emit('sample')"
            >
              {{
                session?.mail_status === 'unsubscribed'
                  ? text('恢复收刊并领取样刊', 'Restore delivery and claim sample')
                  : text('确认领取样刊', 'Get my sample')
              }}
            </button>
            <button
              v-else-if="session"
              class="primary"
              data-action="read-sample"
              @click="emit('preview')"
            >
              {{ text('阅读最新一期', 'Read latest') }}
            </button>
            <a v-else class="primary" href="#live/read">{{
              text('阅读最新一期', 'Read latest')
            }}</a>
            <button class="secondary" @click="choose()">
              {{ text('查看 Pro 方案', 'View Pro plans') }}
            </button>
          </div>
        </template>
        <template v-else>
          <SubscriptionPlans :prices="member.prices" :hide-sample="!allowSample" @choose="choose" />
        </template>
      </template>
      <template v-else>
        <div v-if="ending" class="renewal" role="status">
          <p>{{ ending.until }}</p>
          <p>{{ ending.note }}</p>
        </div>
        <div v-else class="plan-summary" role="status">
          <strong v-if="trial && member.tier === 'pro'">{{ labels.trialing }}</strong>
          <template v-else>
            <strong v-if="member.plan">{{ price(member.plan) }}</strong>
            <span class="accent">
              {{
                member.tier === 'free' && ['active', 'trialing'].includes(member.status)
                  ? text('本期已结束，等待更新', 'Period ended, awaiting update')
                  : receipt && member.status === 'active'
                    ? text('测试付款成功', 'Test payment complete')
                    : labels[member.status]
              }}
            </span>
          </template>
        </div>
        <template v-if="canRenew">
          <div class="renewal" v-if="member.tier === 'pro' && !ending">
            <p v-if="trial && period">{{ text('试用至 ', 'Trial ends ') + period }}</p>
            <p v-if="trial && member.cancel_at_period_end">
              {{
                text(
                  '自动续费已关闭，试用结束后不会扣款。',
                  'Auto-renewal is off. No charge after the trial.',
                )
              }}
            </p>
            <p v-else-if="trial && member.plan">
              {{
                text(
                  `到期后自动续费，${price(member.plan)}（模拟）`,
                  `After the trial, test renewal is ${price(member.plan)}.`,
                )
              }}
            </p>
            <p v-else>
              {{
                period
                  ? text('下次自动续费 · ', 'Renews automatically on ') + period
                  : text('自动续费已开启。', 'Auto-renewal is on.')
              }}
            </p>
          </div>
          <p class="caption">
            {{ text('这是测试订阅，不会实际扣款。', 'Test subscription. No real charges.') }}
          </p>
          <button
            v-if="!confirming"
            ref="renewalButton"
            class="secondary"
            :disabled="busy"
            :data-action="member.cancel_at_period_end ? 'billing-resume' : 'billing-cancel'"
            @click="confirmRenewal(true)"
          >
            {{
              member.cancel_at_period_end
                ? text('恢复自动续费', 'Resume renewal')
                : text('关闭自动续费', 'Cancel renewal')
            }}
          </button>
          <template v-else>
            <p id="renewal-prompt" role="status">{{ renewalPrompt }}</p>
            <div class="action-row" @keydown.esc.stop="confirmRenewal(false)">
              <button
                ref="confirmButton"
                class="primary"
                data-action="billing-confirm"
                aria-describedby="renewal-prompt"
                :aria-busy="busy && operation === 'renewal'"
                :disabled="busy"
                @click="update('renewal')"
              >
                {{
                  member.cancel_at_period_end
                    ? text('确认恢复', 'Confirm renewal')
                    : text('确认关闭', 'Confirm cancellation')
                }}
              </button>
              <button
                class="secondary"
                data-action="billing-back"
                :disabled="busy"
                @click="confirmRenewal(false)"
              >
                {{ text('返回', 'Keep current setting') }}
              </button>
            </div>
          </template>
        </template>
      </template>
    </template>
  </section>
</template>

<style scoped>
.billing {
  display: grid;
  gap: 14px;
  grid-template-columns: minmax(0, 1fr);
  align-content: start;
  width: 100%;
}
.billing header {
  gap: 4px 14px;
}
.billing .title {
  color: var(--ink);
  font-size: 20px;
}
.billing h3 {
  font: 500 16px/26px var(--sans);
  color: var(--headline);
}
.billing .plan-line {
  font-weight: 500;
  border-block: 1px solid var(--rule);
  padding-block: 14px;
}
.plan-line strong {
  font: 700 19px/26px var(--serif);
}
.plan-summary {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 14px;
}
.plan-summary strong {
  font: 700 24px/1.4 var(--serif);
}
.plan-summary span {
  font-size: var(--text-meta);
  font-weight: 500;
}
.renewal {
  border-top: 1px solid var(--rule);
  padding-top: 14px;
  font-variant-numeric: tabular-nums;
}
.renewal p + p {
  margin-top: 6px;
}
.billing > button {
  justify-self: start;
  min-height: 44px;
}
</style>
