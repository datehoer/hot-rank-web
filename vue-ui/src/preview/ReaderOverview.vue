<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AdjustmentsHorizontalIcon,
  ArrowsUpDownIcon,
  BookmarkIcon,
  CheckIcon,
  ChevronRightIcon,
  ComputerDesktopIcon,
  EnvelopeIcon,
  UserCircleIcon,
} from '@heroicons/vue/24/outline'
import { billingDate, billingPrice, endingMembership } from './checkout'
import { accountRequest, type Account } from './readerAccount'
import { useReaderText } from './readerText'

const props = defineProps<{
  session: Account
  syncState: 'guest' | 'syncing' | 'saved' | 'error'
}>()
const emit = defineEmits<{
  open: [section: 'billing' | 'mail' | 'devices']
  settings: [tool: 'manage' | 'sort' | 'display']
  retrySync: []
}>()
const { text, en } = useReaderText()
const member = computed(() => props.session.membership)
const pro = computed(() => member.value?.tier === 'pro')
const trial = computed(() => pro.value && member.value?.status === 'trialing')
const ending = computed(() => endingMembership(member.value, en.value))
const subscription = computed(() => {
  const m = member.value
  const manage = text('管理', 'Manage')
  const plans = text('查看方案', 'View plans')
  if (!m)
    return {
      action: text('查看', 'View'),
      note: text('订阅服务暂不可用', 'Subscriptions unavailable'),
    }
  if (m.pending)
    return {
      action: text('继续付款', 'Continue'),
      note: text('订单待付款，会员尚未开通', 'Payment pending. Membership has not started.'),
    }
  if (ending.value) return { action: manage, note: ending.value.until, renewal: ending.value.note }
  if (pro.value && m.period_end) {
    const date = billingDate(m.period_end, en.value)
    const price = m.plan && billingPrice(m.plan, m.prices, en.value)
    const trialEnd = text(`免费试用至 ${date}`, `Free trial ends ${date}`)
    if (trial.value && m.cancel_at_period_end)
      return {
        action: manage,
        note: trialEnd,
        renewal: text('自动续费已关闭，到期后不会扣款', 'Auto-renewal is off. No further charges.'),
      }
    return {
      action: manage,
      note: trial.value ? trialEnd : text(`下次续费日为 ${date}`, `Renews on ${date}`),
      renewal: !price
        ? text('自动续费已开启', 'Auto-renewal is on')
        : trial.value
          ? text(`到期后自动续费，${price}（模拟）`, `Then renews at ${price}`)
          : text(`自动续费，${price}`, `Auto-renewal at ${price}`),
    }
  }
  if (['active', 'trialing'].includes(m.status))
    return { action: manage, note: text('本期已结束，等待更新', 'Period ended, awaiting update') }
  if (['past_due', 'unpaid', 'incomplete', 'paused'].includes(m.status))
    return { action: manage, note: text('请查看订阅状态', 'Review your subscription') }
  return {
    action: plans,
    note:
      m.status === 'free'
        ? text('尚未订阅 HotDay Pro', 'No HotDay Pro subscription')
        : text('会员已到期', 'Membership ended'),
  }
})
const mailNote = computed(() => {
  if (props.session.suppressed) return text('已停止投递', 'Delivery disabled')
  if (props.session.mail_status === 'paused') return text('已暂停', 'Paused')
  if (props.session.mail_status === 'unsubscribed') return text('已关闭', 'Off')
  if (props.session.mail_status === 'pending') return text('未开启', 'Off')
  return text('已开启', 'On')
})
const settings = computed(
  () =>
    [
      {
        tool: 'manage',
        action: 'layout-following',
        icon: BookmarkIcon,
        label: text('我的关注', 'Following'),
      },
      {
        tool: 'sort',
        action: 'layout-sort',
        icon: ArrowsUpDownIcon,
        label: text('板块排序', 'Board order'),
      },
      {
        tool: 'display',
        action: 'layout-display',
        icon: AdjustmentsHorizontalIcon,
        label: text('显示设置', 'Display'),
      },
    ] as const,
)

// The count is optional. A slow device list must not block account actions.
const count = ref<number>()
let version = 0
async function refreshCount() {
  if (document.hidden) return
  const owner = props.session.account_id
  const request = ++version
  try {
    const { devices } = await accountRequest<{ devices: unknown[] }>('devices', {}, owner)
    if (request === version && props.session.account_id === owner) count.value = devices.length
  } catch {
    if (request === version) count.value = undefined
  }
}
watch(
  () => props.session.account_id,
  () => {
    count.value = undefined
    void refreshCount()
  },
)
onMounted(() => {
  void refreshCount()
  document.addEventListener('visibilitychange', refreshCount)
})
onBeforeUnmount(() => document.removeEventListener('visibilitychange', refreshCount))
</script>

<template>
  <div class="overview">
    <div class="identity">
      <UserCircleIcon aria-hidden="true" />
      <div>
        <bdi>{{ session.full_email ?? session.email }}</bdi>
        <p v-if="pro">
          <strong>{{ ending?.title ?? 'HotDay Pro' }}</strong>
          <span v-if="trial"> · {{ text('免费试用中', 'Free trial') }}</span>
        </p>
        <p v-else-if="member">{{ text('免费读者', 'Free reader') }}</p>
      </div>
    </div>
    <button class="subscription" data-action="account-billing" @click="emit('open', 'billing')">
      <span class="title">
        <strong>{{ text('我的订阅', 'Plan') }}</strong>
        <span v-if="session.billing_enabled" class="mode">{{ text('测试模式', 'Test mode') }}</span>
        <span class="shortcut">
          {{ subscription.action }}<ChevronRightIcon aria-hidden="true" />
        </span>
      </span>
      <span class="billing-note">{{ subscription.note }}</span>
      <span v-if="subscription.renewal" class="billing-note">{{ subscription.renewal }}</span>
    </button>
    <section class="feed">
      <div class="title">
        <h3>{{ text('个性化设置', 'Preferences') }}</h3>
        <div role="status" class="sync">
          <template v-if="syncState === 'error'">
            {{ text('未同步', 'Not synced') }}
            <button data-action="layout-retry" @click="emit('retrySync')">
              {{ text('重试', 'Retry') }}
            </button>
          </template>
          <template v-else-if="syncState === 'saved'"
            ><CheckIcon aria-hidden="true" />{{ text('已同步', 'Synced') }}</template
          >
          <template v-else>{{ text('同步中…', 'Syncing…') }}</template>
        </div>
      </div>
      <nav :aria-label="text('个性化设置', 'Preferences')">
        <button
          v-for="item in settings"
          :key="item.tool"
          class="row"
          :data-action="item.action"
          @click="emit('settings', item.tool)"
        >
          <component :is="item.icon" aria-hidden="true" />{{ item.label }}
          <ChevronRightIcon aria-hidden="true" />
        </button>
      </nav>
    </section>
    <button class="row mail" data-action="account-mail" @click="emit('open', 'mail')">
      <EnvelopeIcon aria-hidden="true" />{{ text('早晚刊邮件', 'Edition emails') }}
      <span class="note">{{ mailNote }}</span>
      <ChevronRightIcon aria-hidden="true" />
    </button>
    <button class="row" data-action="layout-devices" @click="emit('open', 'devices')">
      <ComputerDesktopIcon aria-hidden="true" />{{ text('登录设备', 'Devices') }}
      <span class="note" v-if="count">{{
        text(`${count} 个会话`, count === 1 ? '1 session' : `${count} sessions`)
      }}</span>
      <ChevronRightIcon aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.overview {
  line-height: 1.5;
  text-align: left;
}
.identity,
.row,
.title,
.sync {
  display: flex;
  align-items: center;
  gap: 10px;
}
.identity {
  padding-bottom: 16px;
  gap: 12px;
  overflow-wrap: anywhere;
}
.identity svg {
  flex-shrink: 0;
  width: 40px;
  height: 40px;
  color: var(--muted);
  stroke-width: 1.25;
}
.identity > div {
  min-width: 0;
}
.identity bdi {
  font-weight: 600;
}
.identity p,
.billing-note,
.mode,
.sync,
.note,
.shortcut {
  color: var(--muted);
  font-size: var(--text-meta);
}
.identity p {
  margin-top: 2px;
}
.identity strong {
  font-family: var(--serif);
  color: var(--ink);
}
.identity span {
  color: var(--accent);
}
.subscription,
.feed,
.mail {
  width: 100%;
  border-top: 1px solid var(--rule);
}
.subscription {
  display: block;
  padding: 12px 0 15px;
  text-align: left;
}
.billing-note {
  display: block;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.title {
  min-height: 32px;
  gap: 6px;
  flex-wrap: wrap;
}
.title strong,
h3 {
  font: 700 19px/1.45 var(--serif);
}
.mode {
  margin-left: 4px;
}
.shortcut,
.sync,
.note,
.row svg:nth-child(2):last-child {
  margin-left: auto;
}
.shortcut {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.feed {
  padding: 11px 0 6px;
}
.sync {
  gap: 4px;
}
.sync button {
  min-height: 36px;
}
.row {
  width: 100%;
  min-height: 44px;
  text-align: left;
  padding-block: 8px;
}
.mail {
  padding-top: 14px;
}
.note {
  text-align: right;
  min-width: 0;
  max-width: 45%;
  overflow-wrap: anywhere;
}
svg {
  width: 19px;
  height: 19px;
  flex: none;
}
.row svg:last-child,
.title svg {
  width: 16px;
  height: 16px;
  color: var(--muted);
}
.row:hover,
.row:hover svg,
.subscription:hover strong,
.subscription:hover svg,
.shortcut,
.sync button {
  color: var(--accent);
}
@media (max-width: 390px) {
  .title strong,
  h3 {
    font-size: 17px;
  }
  .row {
    gap: 7px;
  }
  .identity {
    padding-bottom: 12px;
  }
  .mode {
    font-size: 12px;
    margin-left: 0;
  }
}
</style>
