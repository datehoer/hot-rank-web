<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { pressRequest, statusCode, useIssueText, useReaderTask } from './newsletter'
import { useReaderText } from './readerText'
import { dollars, openCheckout, paidPlan, type Offer, type Plan, type Prices } from './checkout'
import { accountRequest, updateAccount, type Account } from './readerAccount'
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
  reactivate: []
}>()
const { text } = useReaderText()
const { date } = useIssueText()
const { busy, error, run } = useReaderTask()
const labels = computed(() => ({
  free: text('尚未开通', 'No subscription'),
  trialing: text('试用中', 'Trial'),
  active: text('会员有效', 'Active'),
  past_due: text('测试付款逾期', 'Test payment overdue'),
  canceled: text('已到期', 'Ended'),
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
  prices: Prices
  pending: Plan | null
}
const member = ref<Membership>()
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
const receipt = ref(false)
const pending = computed(() => !!member.value?.pending)
let mounted = true
let refresh: number | undefined
let checks = 0
function price(plan: Plan) {
  return (
    dollars(member.value!.prices[plan]) +
    (plan === 'month' ? text(' / 月', ' / month') : text(' / 年', ' / year'))
  )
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
  receipt.value =
    member.value?.tier !== 'pro' && props.returning === 'success' && next.tier === 'pro'
  member.value = next
  if (props.session) updateAccount(props.session.account_id, { membership: next })
  emit('entitled', next.tier === 'pro')
  if (props.returning && location.hash === '#live/manage/' + props.token + '/' + props.returning)
    history.replaceState(history.state, '', '#live/manage/' + props.token)
  if (props.returning === 'success' && next.pending && checks++ < 3)
    refresh = window.setTimeout(() => update('status'), 1800)
}
function update(action: 'status' | 'checkout' | 'abandon' | 'renewal') {
  if (busy.value) return
  window.clearTimeout(refresh)
  void run(async () => {
    conflict.value = false
    confirming.value = false
    try {
      if (action === 'checkout') {
        const plan = selected.value
        if (paidPlan(plan) && !props.billingOnly) {
          const account = props.session
          if (mounted) await openCheckout(props.token, plan, () => mounted, account?.account_id)
        }
        return
      }
      const fields =
        action === 'renewal' ? { cancel_at_period_end: !member.value?.cancel_at_period_end } : {}
      const switchTo = mismatch.value ? choice.value : undefined
      storeStatus(await request(action, fields))
      if (action === 'abandon') choose(switchTo)
    } catch (err) {
      if (statusCode(err) !== 409 || action === 'status') {
        emit('entitled', false)
        throw err
      }
      storeStatus(await request('status'))
      conflict.value = true
    }
  })
}
function choose(plan?: Offer) {
  choice.value = plan
  changing.value = !plan
  if (props.session) emit('scrollTop')
  else window.scrollTo(0, 0)
}
function restore(event: PageTransitionEvent) {
  if (event.persisted) update('status')
}
onMounted(() => {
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
            ? 'HotDay Pro'
            : billingOnly
              ? text('会员续订', 'Renewal')
              : paidPlan(selected) || mismatch
                ? text('确认订阅', 'Review plan')
                : !changing && (selected === 'sample' || claimed)
                  ? text('免费样刊', 'Free sample')
                  : text('订阅方案', 'Plans')
        }}
      </h2>
      <button
        class="caption"
        data-action="billing-refresh"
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
    <p v-else-if="busy" role="status">{{ text('正在核对订单…', 'Checking your order…') }}</p>
    <p v-else-if="conflict" role="status">
      {{ text('订单状态有变化，已更新。', 'Your order has been updated.') }}
    </p>
    <template v-if="member && error === null">
      <template v-if="canChoose && (!billingOnly || pending)">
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
              returning === 'success'
                ? text(
                    '正在等待付款确认，请稍后刷新状态。',
                    'Awaiting confirmation. Refresh in a moment.',
                  )
                : text(
                    '这笔订单还未付款，会员尚未开通。',
                    'Payment is still pending. Your membership has not started.',
                  )
            }}
          </p>
          <p class="caption">
            {{
              text(
                'Stripe 将按所选周期模拟续订。请使用测试卡，不会实际扣款。',
                'Stripe simulates renewal. Use a test card only. No real charges.',
              )
            }}
          </p>
          <p v-if="session && !claimed && !billingOnly" class="caption">
            {{
              text(
                '付款后可在会员中心领取一期样刊，不会自动发刊。',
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
              @click="update('abandon')"
            >
              {{ text('放弃本次付款', 'Discard checkout') }}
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
        <p v-if="receipt" role="status" class="accent">
          {{
            text('测试付款成功，会员已开通', 'Test checkout complete. Your membership is active.')
          }}
        </p>
        <dl class="billing-facts">
          <dt>{{ text('会员状态', 'Status') }}</dt>
          <dd role="status">
            {{
              member.tier === 'free' && ['active', 'trialing'].includes(member.status)
                ? text('本期已结束，等待更新', 'Period ended, awaiting update')
                : labels[member.status]
            }}
          </dd>
          <template v-if="member.plan">
            <dt>{{ text('订阅方案', 'Plan') }}</dt>
            <dd>{{ price(member.plan) }}</dd>
          </template>
          <template v-if="canRenew && member.period_end">
            <dt>
              {{
                member.status === 'trialing'
                  ? text('试用至', 'Trial ends')
                  : member.cancel_at_period_end || member.status !== 'active'
                    ? text('本期至', 'Period ends')
                    : text('下次续订', 'Next renewal')
              }}
            </dt>
            <dd>{{ date(member.period_end) }}</dd>
          </template>
          <template v-if="canRenew">
            <dt>{{ text('自动续订', 'Auto-renewal') }}</dt>
            <dd>
              {{ member.cancel_at_period_end ? text('已关闭', 'Off') : text('已开启', 'On') }}
            </dd>
          </template>
          <template v-if="session && member.tier === 'pro'">
            <dt>{{ text('邮件收刊', 'Delivery') }}</dt>
            <dd>
              {{
                session.suppressed
                  ? text('已停止', 'Disabled')
                  : {
                      pending: text('未开启', 'Off'),
                      active: text('已开启', 'On'),
                      paused: text('已暂停', 'Paused'),
                      unsubscribed: text('已退订', 'Unsubscribed'),
                    }[session.mail_status]
              }}
            </dd>
          </template>
        </dl>
        <template v-if="session?.mail_status === 'unsubscribed' && member.tier === 'pro'">
          <button
            v-if="!session.suppressed"
            :disabled="sending"
            class="accent"
            data-action="reactivate"
            @click="emit('reactivate')"
          >
            {{ text('重新启用收刊', 'Re-enable delivery') }}
          </button>
        </template>
        <template v-if="canRenew">
          <p class="caption">
            {{
              member.cancel_at_period_end
                ? text('本期结束后将停止续订。', 'Your membership ends after this period.')
                : text(
                    '测试会员不会实际扣款。退订邮件不影响续订。',
                    'No real charges. Turning off emails does not cancel renewal.',
                  )
            }}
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
                ? text('恢复自动续订', 'Resume renewal')
                : text('取消自动续订', 'Cancel renewal')
            }}
          </button>
          <template v-else>
            <p role="status">
              {{
                member.cancel_at_period_end
                  ? text('到期后继续按原方案模拟续订？', 'Resume test renewal on the same plan?')
                  : text(
                      '确定停止自动续订？会员权益将保留到本期结束。',
                      'Stop renewal? Access continues until the end of the period.',
                    )
              }}
            </p>
            <div class="action-row" @keydown.esc.stop="confirmRenewal(false)">
              <button
                ref="confirmButton"
                class="primary"
                data-action="billing-confirm"
                :disabled="busy"
                @click="update('renewal')"
              >
                {{
                  member.cancel_at_period_end
                    ? text('确认恢复', 'Confirm renewal')
                    : text('确认取消续订', 'Confirm cancellation')
                }}
              </button>
              <button class="secondary" data-action="billing-back" @click="confirmRenewal(false)">
                {{ text('保持现状', 'Keep current setting') }}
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
.billing .billing-facts {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: baseline;
  gap: 12px;
  margin: 0;
  padding: 14px 0;
  border-block: 1px solid var(--rule);
}
.billing-facts dt {
  color: var(--muted);
  font-size: var(--text-meta);
}
.billing-facts dd {
  text-align: right;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.billing > button {
  justify-self: start;
  min-height: 44px;
}
</style>
