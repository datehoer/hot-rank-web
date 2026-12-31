<script setup lang="ts">
import { computed } from 'vue'
import {
  ArrowsUpDownIcon,
  BookmarkIcon,
  CheckIcon,
  ChevronRightIcon,
  ComputerDesktopIcon,
  EnvelopeIcon,
  AdjustmentsHorizontalIcon,
  UserCircleIcon,
} from '@heroicons/vue/24/outline'
import { dollars } from './checkout'
import type { Account } from './readerAccount'
import { useIssueText } from './newsletter'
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
const loginTime = computed(() =>
  new Intl.DateTimeFormat(en.value ? 'en-GB' : 'zh-CN', {
    year: 'numeric',
    month: en.value ? 'short' : '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(props.session.signed_in_at)),
)
const { date } = useIssueText()
const member = computed(() => props.session.membership)
const pro = computed(() => member.value?.tier === 'pro')
const membershipNote = computed(() => {
  const m = member.value
  if (!m) return text('订阅服务暂不可用', 'Subscriptions unavailable')
  if (m.pending) return text('订单待付款，会员尚未开通', 'Payment pending')
  if (pro.value && m.period_end) {
    const end = date(m.period_end)
    if (m.cancel_at_period_end)
      return text('已关闭自动续费 · 可用至 ', 'Renewal off · Access until ') + end
    if (m.status === 'trialing') return text('本期 $0 · 试用至 ', '$0 trial until ') + end
    const amount = m.plan && dollars(m.prices[m.plan])
    return (
      (amount
        ? amount +
          (m.plan === 'year' ? text(' / 年', ' / year') : text(' / 月', ' / month')) +
          ' · '
        : '') +
      text('下次续费 ', 'Renews ') +
      end
    )
  }
  if (['past_due', 'unpaid', 'incomplete', 'paused'].includes(m.status))
    return text('请查看订阅状态', 'Review your subscription')
  if (m.status !== 'free') return text('会员已到期', 'Membership ended')
  return text('免费读者', 'Free reader')
})
const mailNote = computed(() => {
  if (props.session.suppressed) return text('已停止投递', 'Delivery disabled')
  if (props.session.mail_status === 'paused') return text('已暂停', 'Paused')
  if (props.session.mail_status === 'unsubscribed') return text('已关闭', 'Off')
  if (props.session.mail_status === 'pending') return text('未开启', 'Off')
  return props.session.sample_claimed ? text('已领取样刊', 'Sample claimed') : text('已开启', 'On')
})
</script>

<template>
  <div class="overview">
    <div class="identity">
      <UserCircleIcon aria-hidden="true" />
      <div>
        <bdi>{{ session.email }}</bdi>
        <p v-if="session.signed_in_at">{{ text('本次登录', 'Signed in') }} · {{ loginTime }}</p>
      </div>
    </div>
    <button
      class="account-row subscription"
      data-action="account-billing"
      @click="emit('open', 'billing')"
    >
      <span class="plan"
        ><strong>{{ pro ? 'HotDay Pro' : text('我的订阅', 'Subscription') }}</strong
        ><span>{{ membershipNote }}</span></span
      >
      <span class="shortcut">{{
        member?.pending
          ? text('继续付款', 'Continue')
          : member?.status === 'free'
            ? text('查看方案', 'Plans')
            : text('管理订阅', 'Manage')
      }}</span>
      <ChevronRightIcon aria-hidden="true" />
    </button>
    <section class="feed">
      <div class="feed-title">
        <h3>{{ text('热榜偏好', 'Feed settings') }}</h3>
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
      <nav :aria-label="text('热榜偏好', 'Feed settings')">
        <button data-action="layout-following" @click="emit('settings', 'manage')">
          <BookmarkIcon aria-hidden="true" />{{ text('管理关注', 'Following') }}
        </button>
        <button data-action="layout-sort" @click="emit('settings', 'sort')">
          <ArrowsUpDownIcon aria-hidden="true" />{{ text('板块排序', 'Boards') }}
        </button>
        <button data-action="layout-display" @click="emit('settings', 'display')">
          <AdjustmentsHorizontalIcon aria-hidden="true" />{{ text('显示设置', 'Display') }}
        </button>
      </nav>
    </section>
    <button class="account-row" data-action="account-mail" @click="emit('open', 'mail')">
      <EnvelopeIcon aria-hidden="true" />{{ text('早晚刊邮件', 'Edition emails') }}
      <span class="note">{{ mailNote }}</span
      ><ChevronRightIcon aria-hidden="true" />
    </button>
    <button class="account-row" data-action="layout-devices" @click="emit('open', 'devices')">
      <ComputerDesktopIcon aria-hidden="true" />{{ text('登录设备', 'Signed-in devices') }}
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
.account-row,
.feed-title,
nav,
nav button,
.sync {
  display: flex;
  align-items: center;
  gap: 10px;
}
.identity {
  padding: 3px 0 20px;
  gap: 14px;
  overflow-wrap: anywhere;
}
.identity svg {
  width: 42px;
  height: 42px;
  color: var(--muted);
  stroke-width: 1.2;
}
.identity bdi {
  font-weight: 500;
}
.identity p,
.plan span,
.sync,
.note,
.shortcut {
  color: var(--muted);
  font-size: var(--text-meta);
}
.identity p {
  margin-top: 3px;
}
.account-row,
.feed {
  width: 100%;
  border-top: 1px solid var(--rule);
  padding: 18px 0;
}
.account-row {
  text-align: left;
  min-height: 60px;
}
.account-row:last-child {
  padding-bottom: 6px;
}
svg {
  width: 20px;
  height: 20px;
  flex: none;
}
.account-row svg:last-child {
  width: 17px;
  height: 17px;
  color: var(--muted);
}
.account-row .note,
.account-row .shortcut,
.account-row svg:nth-child(2):last-child {
  margin-left: auto;
}
.account-row:hover,
.account-row:hover svg,
.shortcut,
.sync button,
nav button:hover {
  color: var(--accent);
}
.shortcut {
  flex: none;
}
.plan {
  display: grid;
  min-width: 0;
  gap: 4px;
}
.plan strong,
h3 {
  font: 700 20px/1.5 var(--serif);
}
.feed-title {
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0 8px;
}
.sync {
  gap: 4px;
  min-height: 32px;
}
.sync svg {
  width: 16px;
  height: 16px;
}
.sync button {
  min-height: 36px;
}
nav {
  margin-top: 8px;
  justify-content: space-between;
  gap: 6px;
}
nav button {
  min-height: 44px;
  gap: 7px;
}
nav button svg {
  width: 18px;
  height: 18px;
}
@media (max-width: 500px) {
  .account-row,
  .feed {
    padding: 15px 0;
  }
  .identity {
    gap: 10px;
    padding-bottom: 16px;
  }
  .identity svg {
    width: 34px;
    height: 34px;
  }
  nav button {
    flex-direction: column;
    gap: 5px;
    justify-content: center;
    font-size: var(--text-meta);
    min-width: 0;
    flex: 1;
  }
  nav {
    margin-top: 12px;
  }
  .subscription {
    display: grid;
    grid-template-columns: 1fr auto auto;
    gap: 6px;
  }
  .plan {
    display: contents;
  }
  .plan span {
    grid-row: 2;
    grid-column: 1/-1;
  }
}
</style>
