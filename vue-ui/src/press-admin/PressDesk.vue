<script setup lang="ts">
import { computed, ref, watchEffect, nextTick } from 'vue'
import { useDesk, people, metrics } from './dashboard'
import { labels } from './labels'

const {
  key,
  start,
  end,
  data,
  issue,
  detail,
  tab,
  busy,
  error,
  result,
  manual,
  reason,
  ready,
  logout,
  select,
  operate,
  refresh,
} = useDesk()
const en = ref(false)
const dark = ref(matchMedia('(prefers-color-scheme: dark)').matches)
try {
  en.value = localStorage.getItem('hotday-review-locale') === 'en'
  const theme = localStorage.getItem('hotday-review-dark')
  if (theme !== null) dark.value = theme === 'true'
} catch {
  /* Storage is optional */
}
const text = (zh: string, english: string) => (en.value ? english : zh)
const label = (id: string) => labels[id]?.[en.value ? 1 : 0] ?? id
const stamp = (iso: string) => iso.replace('T', ' ').slice(0, 16)
const scope = computed(() => {
  if (!data.value?.start && !data.value?.end) return text('全部日期', 'All dates')
  return [data.value.start || '…', data.value.end || '…'].join(' – ')
})
watchEffect(() => {
  document.documentElement.lang = text('zh-CN', 'en')
  document.documentElement.classList.toggle('dark', dark.value)
  document.documentElement.style.colorScheme = dark.value ? 'dark' : 'light'
  document.title = 'HotDay · ' + text('订阅管理', 'Subscription desk')
})
function resetDates() {
  start.value = end.value = ''
  void refresh()
}
function chooseManual(job: NonNullable<typeof manual.value>) {
  manual.value = job
  reason.value = ''
}
window.addEventListener('pagehide', logout)
const panel = ref<HTMLElement>()
async function pick(next: NonNullable<typeof issue.value>) {
  await select(next)
  await nextTick()
  if (matchMedia('(max-width: 850px)').matches) panel.value?.focus()
}
</script>

<template>
  <main class="desk" :aria-busy="busy">
    <header class="line">
      <a class="logo" href="/" aria-label="HotDay">HotDay<span>.</span></a>
      <h1>{{ text('订阅管理', 'Subscription desk') }}</h1>
      <nav>
        <button @click="en = !en">{{ text('English', '中文') }}</button>
        <button @click="dark = !dark">
          {{ dark ? text('浅色', 'Light') : text('深色', 'Dark') }}
        </button>
        <button v-if="data" :disabled="busy" @click="logout">{{ text('退出', 'Sign out') }}</button>
      </nav>
    </header>
    <form v-if="!data" class="login" autocomplete="off" @submit.prevent="refresh">
      <p class="kicker">{{ text('HotDay 全球早晚刊', 'HotDay daily editions') }}</p>
      <h2>{{ text('进入管理后台', 'Administrator sign-in') }}</h2>
      <p>
        {{
          text(
            '密钥仅在本页使用。刷新或退出后需重新输入。',
            'The key is kept in memory until you refresh or sign out.',
          )
        }}
      </p>
      <label for="admin-key">{{ text('管理密钥', 'Admin key') }}</label>
      <input
        id="admin-key"
        v-model.trim="key"
        type="password"
        required
        autocomplete="off"
        :disabled="busy"
      />
      <button class="primary" :disabled="busy || !key">
        {{ busy ? text('验证中…', 'Checking…') : text('进入后台', 'Sign in') }}
      </button>
    </form>
    <div v-if="error || (data && (result || busy))" class="message" role="status">
      <strong v-if="error">{{ label(error) }}</strong>
      <span v-else-if="busy">{{ text('处理中…', 'Working…') }}</span>
      <span v-else-if="result"
        >{{ label(result.action) }} ·
        {{ text(`已处理 ${result.count} 条`, `${result.count} processed`) }}</span
      >
      <button v-if="data && !busy" @click="refresh">
        {{ text('刷新记录', 'Refresh records') }}
      </button>
    </div>
    <template v-if="data">
      <div class="line overview">
        <div>
          <h2>{{ text('订阅概览', 'Subscribers') }}</h2>
          <p>{{ stamp(data.now) }} · {{ text('北京时间', 'Beijing time') }}</p>
        </div>
        <form class="range" @submit.prevent="refresh">
          <label
            >{{ text('从', 'From') }}<input v-model="start" type="date" :max="end" :disabled="busy"
          /></label>
          <label
            >{{ text('至', 'To') }}<input v-model="end" type="date" :min="start" :disabled="busy"
          /></label>
          <button class="outline" :disabled="busy">{{ text('刷新', 'Refresh') }}</button>
          <button type="button" :disabled="busy" @click="resetDates">
            {{ text('全部日期', 'All dates') }}
          </button>
        </form>
      </div>
      <dl class="metrics people">
        <div v-for="metric in people" :key="metric">
          <dt>{{ label(metric) }}</dt>
          <dd>{{ data.counts[metric] }}</dd>
        </div>
      </dl>
      <p class="note">
        {{
          text(
            '早晚刊分别计入当日可投人数，合计按读者去重。新增确认、退订及刊期按所选日期统计，含首尾两天。',
            'Readers of both editions count once in the eligible total. The inclusive range filters sign-ups, cancellations and issues.',
          )
        }}
        {{ scope }}
      </p>
      <div class="workspace">
        <aside>
          <h2>
            {{ text('刊期', 'Issues') }} <span>{{ data.issues.length }}</span>
          </h2>
          <p v-if="!data.issues.length">
            {{ text('这段时间没有刊物。', 'No issues in this range.') }}
          </p>
          <div class="issue-list">
            <button
              v-for="i in data.issues"
              :key="i.id"
              :data-issue="i.id"
              :aria-current="i.id === issue?.id"
              :disabled="busy"
              @click="pick(i)"
            >
              <span class="line"
                ><b>{{ label(i.slot) }} № {{ i.number }}</b
                ><time>{{ i.date }}</time></span
              >
              <span class="headline">{{ i.title }}</span>
              <small
                >{{ label(i.paused ? 'paused' : i.state) }} ·
                {{
                  i.started
                    ? text(
                        `对方接收 ${i.received} / ${i.expected}`,
                        `Received ${i.received} / ${i.expected}`,
                      )
                    : text(`预计 ${i.estimate} 人`, `${i.estimate} eligible`)
                }}</small
              >
            </button>
          </div>
          <div v-if="data.rejections.length" class="rejections">
            <h3>{{ text('未通过校验', 'Rejected imports') }} · {{ data.rejections.length }}</h3>
            <p v-for="(r, j) in data.rejections" :key="j">
              № {{ r.number }} · {{ label(r.reason) }} <br /><time>{{ stamp(r.created_at) }}</time>
            </p>
          </div>
        </aside>
        <section v-if="issue && detail" ref="panel" tabindex="-1" class="panel">
          <div class="line">
            <h2>{{ label(issue.slot) }} № {{ issue.number }}</h2>
            <span class="meta"
              >{{ issue.date }} · v{{ issue.version }} · {{ label(issue.state) }}</span
            >
          </div>
          <h3>{{ issue.title }}</h3>
          <div v-if="ready" class="commands">
            <a :href="`/api/press/issues/${issue.id}/html`" target="_blank" rel="noopener"
              >{{ text('预览邮件', 'Preview email') }} ↗</a
            >
            <button data-action="test" :disabled="busy" @click="operate('test')">
              {{ text('试发一封', 'Send test') }}
            </button>
            <button
              v-if="!issue.started"
              class="primary"
              data-action="start"
              :disabled="busy"
              @click="operate('start')"
            >
              {{ label('start') }} · {{ issue.estimate }}
            </button>
            <button
              v-else-if="issue.paused"
              class="outline"
              data-action="resume"
              :disabled="busy"
              @click="operate('resume')"
            >
              {{ label('resume') }}
            </button>
            <button
              v-else
              class="outline"
              data-action="pause"
              :disabled="busy"
              @click="operate('pause')"
            >
              {{ label('pause') }}
            </button>
            <button
              v-if="issue.started || detail.deliveries.length"
              class="primary"
              data-action="drain"
              :disabled="busy || issue.paused"
              @click="operate('drain')"
            >
              {{ label('drain') }}
            </button>
            <button data-action="reconcile" :disabled="busy" @click="operate('reconcile')">
              {{ label('reconcile') }}
            </button>
          </div>
          <p v-else class="note">
            {{
              text(
                '仅可投递已发布且通过校验的刊物。',
                'Only validated, published issues can be sent.',
              )
            }}
          </p>
          <h4>
            {{ text('常规投递', 'Regular deliveries') }}
            <span v-if="issue.paused">{{ label('paused') }}</span>
          </h4>
          <dl class="metrics">
            <div v-for="metric in metrics" :key="metric">
              <dt>{{ label(metric) }}</dt>
              <dd
                :class="{
                  attention: (metric === 'unknown' || metric === 'failed') && issue[metric] > 0,
                }"
              >
                {{ issue[metric] }}
              </dd>
            </div>
          </dl>
          <p class="note">
            {{
              text(
                '服务受理包含对方已接收的邮件。首次赠阅、试发和补发另计。',
                'Submissions include received mail. Welcome copies, tests and resends are counted separately.',
              )
            }}
          </p>
          <div class="extras">
            <p>
              {{ label('first') }} <b>{{ issue.first }}</b> · {{ label('test') }}
              <b>{{ issue.tests }}</b> · {{ label('manual') }} <b>{{ issue.manual }}</b> ·
              {{ text('PDF 下载', 'PDF requests') }} <b>{{ issue.downloads }}</b>
            </p>
            <p>
              {{ text('有帮助', 'Helpful') }} <b>{{ issue.ratings[2] }}</b> ·
              {{ text('一般', 'Neutral') }} <b>{{ issue.ratings[1] }}</b> ·
              {{ text('没有帮助', 'Unhelpful') }} <b>{{ issue.ratings[0] }}</b>
            </p>
          </div>
          <nav class="records">
            <button
              data-tab="deliveries"
              :aria-pressed="tab === 'deliveries'"
              @click="tab = 'deliveries'"
            >
              {{ text('投递记录', 'Deliveries') }} · {{ detail.deliveries.length }}
            </button>
            <button data-tab="events" :aria-pressed="tab === 'events'" @click="tab = 'events'">
              {{ text('操作历史', 'History') }} · {{ detail.events.length }}
            </button>
          </nav>
          <template v-if="tab === 'deliveries'">
            <p v-if="!detail.deliveries.length" class="empty">
              {{ text('本期还没有投递记录。', 'No deliveries for this issue yet.') }}
            </p>
            <details v-for="job in detail.deliveries" :key="job.id" :data-job="job.id">
              <summary>
                <span class="line"
                  ><span>#{{ job.id }} · {{ job.email }}</span
                  ><b>{{ label(job.kind) }} · {{ label(job.status) }}</b></span
                >
              </summary>
              <p>
                <span v-if="job.subscriber_id"
                  >{{ text('读者', 'Reader') }} #{{ job.subscriber_id }} ·
                </span>
                {{ text('尝试次数', 'Attempts') }} {{ job.attempts }} · {{ stamp(job.created_at) }}
                <span v-if="job.reason">· {{ label(job.reason) }}</span>
              </p>
              <p v-if="job.submitted_at">{{ label('submitted') }} {{ stamp(job.submitted_at) }}</p>
              <p v-if="job.received_at">{{ label('received') }} {{ stamp(job.received_at) }}</p>
              <p v-if="job.retry_at">
                {{ text('下次重试', 'Next retry') }} {{ stamp(job.retry_at) }}
              </p>
              <button
                v-if="ready && job.status === 'failed' && !job.submitted_at"
                data-action="retry"
                class="outline"
                :disabled="busy"
                @click="operate('retry', job)"
              >
                {{ label('retry') }}
              </button>
              <template
                v-if="
                  ready &&
                  job.subscriber_id &&
                  ['submitted', 'received', 'skipped', 'failed'].includes(job.status)
                "
              >
                <button
                  v-if="manual?.id !== job.id"
                  class="outline"
                  :disabled="busy"
                  @click="chooseManual(job)"
                >
                  {{ label('manual') }}
                </button>
                <form v-else class="resend" @submit.prevent="operate('manual', job)">
                  <label
                    >{{
                      text(
                        '补发原因（勿含邮箱、链接或密钥）',
                        'Reason for resending (omit addresses, links or keys)',
                      )
                    }}<input v-model="reason" type="text" required maxlength="200"
                  /></label>
                  <button class="primary" data-action="manual" :disabled="busy || !reason.trim()">
                    {{ text('确认补发', 'Confirm resend') }}
                  </button>
                  <button type="button" :disabled="busy" @click="manual = undefined">
                    {{ text('取消', 'Cancel') }}
                  </button>
                </form>
              </template>
            </details>
          </template>
          <template v-else>
            <p v-if="!detail.events.length" class="empty">
              {{ text('本期暂无操作。', 'No activity yet.') }}
            </p>
            <div v-for="ev in detail.events" :key="ev.id" class="event line">
              <span
                ><b v-if="ev.delivery_id">#{{ ev.delivery_id }} · </b>{{ label(ev.action)
                }}<span v-if="ev.reason">
                  · {{ ev.action === 'manual' ? ev.reason : label(ev.reason) }}</span
                ></span
              >
              <time>{{ stamp(ev.created_at) }}</time>
            </div>
          </template>
        </section>
      </div>
    </template>
  </main>
</template>
