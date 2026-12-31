<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  ArrowRightOnRectangleIcon,
  ComputerDesktopIcon,
  DevicePhoneMobileIcon,
  WindowIcon,
} from '@heroicons/vue/24/outline'
import { accountRequest, setSession, viewer, type Account } from './readerAccount'
import { useReaderText } from './readerText'

interface Device {
  id: string
  current: boolean
  browser: string
  platform: string
  signed_in_at: string
  last_active_at: string
  expires_at: string
}

const props = defineProps<{ session: Account }>()
const emit = defineEmits<{ logoutAll: [] }>()
const { en, text } = useReaderText()
const devices = shallowRef<Device[]>()
const busy = ref(false)
const loadFailed = ref(false)
const signOutFailed = ref(false)
const target = shallowRef<Device | 'all'>()
const cancelButton = ref<HTMLButtonElement>()
const signOutAllButton = ref<HTMLButtonElement>()
const summary = ref<HTMLElement>()
let trigger: HTMLButtonElement | undefined

// Show this session immediately. The list of other devices lives only in this view.
const rows = computed<Device[]>(
  () =>
    devices.value ?? [
      {
        id: 'current',
        current: true,
        browser: '',
        platform: '',
        signed_in_at: props.session.signed_in_at,
        last_active_at: props.session.last_active_at,
        expires_at: props.session.expires_at,
      },
    ],
)
const formatter = computed(
  () =>
    new Intl.DateTimeFormat(en.value ? 'en-GB' : 'zh-CN', {
      year: 'numeric',
      month: en.value ? 'short' : '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }),
)
function date(iso: string) {
  return formatter.value.format(new Date(iso))
}
function name(device: Device) {
  const label = [device.browser, device.platform]
    .filter((value) => value && value !== 'Unknown')
    .join(' · ')
  if (label) return label
  return devices.value
    ? text('设备信息暂缺', 'Device details unavailable')
    : text('此浏览器', 'This browser')
}
function icon(platform: string) {
  if (['Android', 'iOS'].includes(platform)) return DevicePhoneMobileIcon
  if (['macOS', 'Windows', 'Linux', 'ChromeOS'].includes(platform)) return ComputerDesktopIcon
  return WindowIcon
}
const prompt = computed(() => {
  const device = target.value
  if (!device) return ''
  if (device === 'all')
    return text(
      '退出所有设备？当前设备也会退出，再次登录需要邮箱验证码。',
      'Sign out on all devices, including this one? You’ll need an email code to sign in again.',
    )
  return text(
    `退出 ${name(device)}（${date(device.signed_in_at)} 登录）？当前设备会保持登录。`,
    `Sign out of ${name(device)} (signed in ${date(device.signed_in_at)})? You’ll stay signed in here.`,
  )
})

async function ask(device: Device | 'all', event: MouseEvent) {
  if (busy.value || target.value) return
  trigger = event.currentTarget as HTMLButtonElement
  target.value = device
  await nextTick()
  cancelButton.value?.focus({ preventScroll: true })
  summary.value?.scrollIntoView({ block: 'nearest' })
}
async function cancel() {
  if (busy.value) return
  signOutFailed.value = false
  target.value = undefined
  await nextTick()
  if (trigger?.isConnected) trigger.focus()
  else signOutAllButton.value?.focus()
  trigger = undefined
}

// Background refreshes can only list sessions. Keep any open confirmation intact.
async function refresh() {
  if (busy.value || target.value) return
  const owner = props.session.account_id
  busy.value = true
  try {
    const result = await accountRequest<{ devices: Device[] }>('devices', {}, owner)
    if (viewer.value?.account_id !== owner) return
    devices.value = result.devices
    loadFailed.value = false
  } catch {
    loadFailed.value = true
  } finally {
    busy.value = false
  }
}

function refreshWhenVisible() {
  if (!document.hidden) void refresh()
}
onMounted(() => {
  void refresh()
  document.addEventListener('visibilitychange', refreshWhenVisible)
})
onBeforeUnmount(() => document.removeEventListener('visibilitychange', refreshWhenVisible))

async function confirmSignOut() {
  const selected = target.value
  if (busy.value || !selected) return
  const owner = props.session.account_id
  busy.value = true
  try {
    if (selected === 'all') {
      await accountRequest('logout-all', {}, owner)
      // The dialog may have closed or a different reader may have signed in.
      if (viewer.value?.account_id === owner) {
        setSession({ authenticated: false })
        emit('logoutAll')
      }
      return
    }
    const result = await accountRequest<{ devices: Device[] }>('revoke', { id: selected.id }, owner)
    if (viewer.value?.account_id !== owner) return
    signOutFailed.value = false
    devices.value = result.devices
    target.value = undefined
    trigger = undefined
    await nextTick()
    summary.value?.focus({ preventScroll: true })
  } catch {
    signOutFailed.value = true
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="devices" :aria-busy="busy">
    <div class="list-tools">
      <span v-if="loadFailed" role="alert">{{
        devices
          ? text('刷新失败，仍显示上次的列表。', 'Refresh failed. Showing the previous list.')
          : text('无法读取设备列表。', 'Couldn’t load devices.')
      }}</span>
      <span v-else-if="devices" role="status">{{
        text(
          `共 ${devices.length} 个登录会话`,
          devices.length === 1 ? '1 active session' : `${devices.length} active sessions`,
        )
      }}</span>
      <span v-else role="status">{{ text('正在读取登录设备…', 'Loading devices…') }}</span>
      <button
        :data-action="loadFailed ? 'devices-retry' : 'devices-refresh'"
        :disabled="busy || !!target"
        @click="refresh"
      >
        {{
          busy && !target
            ? text('刷新中…', 'Refreshing…')
            : loadFailed
              ? text('重试', 'Retry')
              : text('刷新列表', 'Refresh')
        }}
      </button>
    </div>
    <p class="hint">
      {{
        text(
          '同一设备上的不同浏览器会分开显示。',
          'Different browsers on the same device appear separately.',
        )
      }}
    </p>
    <article v-for="device in rows" :key="device.id" :data-current="device.current">
      <header>
        <component :is="icon(device.platform)" aria-hidden="true" />
        <h3>{{ name(device) }}</h3>
        <span v-if="device.current">{{ text('当前登录', 'This session') }}</span>
        <button
          v-else
          data-action="device-revoke"
          :disabled="busy || loadFailed || !!target"
          :aria-label="
            text('退出 ', 'Sign out of ') + name(device) + ' · ' + date(device.signed_in_at)
          "
          @click="ask(device, $event)"
        >
          {{ text('退出登录', 'Sign out') }}
        </button>
      </header>
      <dl>
        <div>
          <dt>{{ text('登录时间', 'Signed in') }}</dt>
          <dd>
            <time :datetime="device.signed_in_at">{{ date(device.signed_in_at) }}</time>
          </dd>
        </div>
        <div>
          <dt>{{ text('上次活动', 'Last active') }}</dt>
          <dd>
            <time :datetime="device.last_active_at">{{ date(device.last_active_at) }}</time>
          </dd>
        </div>
        <div>
          <dt>{{ text('有效期至', 'Expires') }}</dt>
          <dd>
            <time :datetime="device.expires_at">{{ date(device.expires_at) }}</time>
          </dd>
        </div>
      </dl>
    </article>
    <footer ref="summary" tabindex="-1">
      <template v-if="target">
        <p id="device-prompt" role="status">{{ prompt }}</p>
        <p v-if="signOutFailed" role="alert" :class="{ retrying: busy }">
          {{ text('退出失败，请重试。', 'Sign-out failed. Try again.') }}
        </p>
        <div class="device-actions">
          <button
            ref="cancelButton"
            data-action="device-cancel"
            :disabled="busy"
            aria-describedby="device-prompt"
            @click="cancel"
          >
            {{ text('取消', 'Cancel') }}
          </button>
          <button
            class="confirm"
            data-action="device-confirm"
            :disabled="busy"
            aria-describedby="device-prompt"
            @click="confirmSignOut"
          >
            {{ busy ? text('正在退出…', 'Signing out…') : text('确认退出', 'Sign out') }}
          </button>
        </div>
      </template>
      <template v-else>
        <p class="note">
          {{
            text(
              '连续 30 天未使用会自动退出，每次登录最长保留 90 天。时间按当前设备的时区显示。',
              'Sign-in expires after 30 days of inactivity or 90 days in total. Times are local to this device.',
            )
          }}
        </p>
        <div class="device-actions">
          <button
            ref="signOutAllButton"
            class="all"
            data-action="device-logout-all"
            :disabled="busy || loadFailed || !devices"
            @click="ask('all', $event)"
          >
            <ArrowRightOnRectangleIcon aria-hidden="true" />{{
              text('退出所有设备', 'Sign out everywhere')
            }}
          </button>
        </div>
      </template>
    </footer>
  </section>
</template>

<style scoped>
.devices {
  font-size: var(--text-meta);
  line-height: 22px;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.list-tools,
header,
.device-actions,
.all {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
}
.list-tools {
  justify-content: space-between;
}
.list-tools button {
  min-width: 5.5em;
  text-align: right;
}
.hint {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--rule);
}
article {
  padding: 10px 0 16px;
  border-bottom: 1px solid var(--rule);
}
footer {
  padding-top: 16px;
  outline: none;
}
h3 {
  margin-right: auto;
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 24px;
}
svg {
  width: 21px;
  flex: none;
}
header span,
button {
  flex: none;
  color: var(--accent);
}
button {
  min-height: 44px;
}
button:enabled:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}
button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
button:disabled {
  color: var(--muted);
}
dl {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 8px;
}
dt,
.note,
.hint {
  color: var(--muted);
}
.device-actions {
  margin-top: 10px;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 0 20px;
}
.all {
  gap: 6px;
}
.all svg {
  width: 18px;
}
[role='alert'] {
  color: var(--accent);
}
.retrying {
  visibility: hidden;
}
.device-actions [data-action='device-cancel'] {
  color: var(--ink);
}
.confirm {
  width: 122px;
  border-radius: 6px;
  background: var(--ink);
  color: var(--paper);
  font-weight: 500;
}
@media (max-width: 555px) {
  dl {
    grid-template-columns: minmax(0, 1fr);
    gap: 5px;
  }
  dl div {
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 0 8px;
  }
}
</style>
