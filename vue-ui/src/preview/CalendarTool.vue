<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getYellowCalendar, type YellowCalendarData } from '@/api/hotRank'

const emit = defineEmits<{ close: [] }>()
const { locale } = useI18n()
const en = computed(() => locale.value === 'en')
const dialog = ref<HTMLDialogElement>()
const loading = ref(true)
const info = ref<YellowCalendarData>()
const today = new Date()
const currentMonth = new Date(today.getFullYear(), today.getMonth(), 1)
const month = ref(currentMonth)
const showingToday = computed(() => month.value.getTime() === currentMonth.getTime())
const week = computed(() =>
  en.value
    ? ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
    : ['日', '一', '二', '三', '四', '五', '六'],
)
const monthName = computed(() =>
  en.value
    ? month.value.toLocaleDateString('en', { year: 'numeric', month: 'long' })
    : month.value.getFullYear() + ' 年 ' + (month.value.getMonth() + 1) + ' 月',
)
const days = computed(() => {
  const year = month.value.getFullYear(),
    m = month.value.getMonth()
  const n = new Date(year, m + 1, 0).getDate(),
    first = month.value.getDay()
  return Array.from({ length: first + n }, (_, i) => {
    const day = i - first + 1
    return {
      day: day > 0 ? day : null,
      weekend: i % 7 === 0 || i % 7 === 6,
      today: showingToday.value && day === today.getDate(),
    }
  })
})
function turn(delta: number) {
  month.value = new Date(month.value.getFullYear(), month.value.getMonth() + delta, 1)
}
function reset() {
  month.value = currentMonth
}
// The endpoint serves one daily almanac. Keep its date independent of month navigation.
const almanacDate = computed(() => {
  const parts = info.value?.gregorian_calendar?.match(/(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日/)
  return parts ? new Date(+parts[1], +parts[2] - 1, +parts[3]) : today
})
const heading = computed(() => {
  const date = almanacDate.value
  return en.value
    ? date.toLocaleDateString('en', { month: 'long', day: 'numeric', weekday: 'long' })
    : date.getMonth() +
        1 +
        ' 月 ' +
        date.getDate() +
        ' 日  ·  ' +
        date.toLocaleDateString('zh-CN', { weekday: 'long' })
})
const weekend = computed(() => {
  const d = 6 - almanacDate.value.getDay()
  if (d === 6 || !d) return en.value ? 'Weekend' : '今天就是周末'
  return en.value
    ? d + ' day' + (d === 1 ? '' : 's') + ' until the weekend'
    : '距周末还有 ' + d + ' 天'
})
const lunar = computed(() =>
  info.value?.lunar_calendar.replace(
    /^农历[（(]阴历[)）]\s*/,
    en.value ? 'Lunar calendar · ' : '农历',
  ),
)
async function load() {
  loading.value = true
  try {
    const { code, data } = await getYellowCalendar()
    if (
      code !== 200 ||
      typeof data?.lunar_calendar !== 'string' ||
      !Array.isArray(data.good_actions) ||
      !Array.isArray(data.bad_actions)
    )
      throw new Error()
    info.value = data
  } catch {
    info.value = undefined
  } finally {
    loading.value = false
  }
}
onMounted(() => {
  dialog.value?.showModal()
  void load()
})
onBeforeUnmount(() => dialog.value?.close())
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="calendar-tool"
      aria-labelledby="calendar-title"
      @close="emit('close')"
      @click.self="dialog?.close()"
    >
      <div class="panel">
        <header>
          <h2 id="calendar-title">{{ en ? 'Calendar & almanac' : '日历与黄历' }}</h2>
          <button
            type="button"
            class="icon close"
            autofocus
            :aria-label="en ? 'Close' : '关闭'"
            @click="dialog?.close()"
          >
            <img width="22" height="22" src="./calendar-art/XMark.svg" alt="" />
          </button>
        </header>
        <div class="month">
          <button
            class="icon prev"
            :aria-label="en ? 'Previous month' : '上个月'"
            @click="turn(-1)"
          >
            <img width="18" height="18" src="./calendar-art/ChevronLeft.svg" alt="" />
          </button>
          <h3 aria-live="polite">{{ monthName }}</h3>
          <button class="icon next" :aria-label="en ? 'Next month' : '下个月'" @click="turn(1)">
            <img width="18" height="18" src="./calendar-art/ChevronRight.svg" alt="" />
          </button>
        </div>
        <div class="days" :key="month.getTime()">
          <span v-for="label in week" :key="label" class="weekday">{{ label }}</span>
          <span
            v-for="(cell, i) in days"
            :key="i"
            :class="{ weekend: cell.weekend }"
            :aria-current="cell.today ? 'date' : undefined"
            >{{ cell.day }}</span
          >
        </div>
        <section class="almanac">
          <div class="date">
            <h4>{{ heading }}</h4>
            <button v-if="!showingToday" @click="reset">{{ en ? 'Today' : '回到今天' }}</button>
          </div>
          <div v-if="loading" role="status" class="state">
            <span class="spinner" aria-hidden="true"></span
            >{{ en ? 'Loading almanac…' : '正在读取黄历…' }}
          </div>
          <div v-else-if="!info" class="state" role="alert">
            {{ en ? 'Almanac unavailable' : '暂时无法读取黄历'
            }}<button @click="load">{{ en ? 'Retry' : '重试' }}</button>
          </div>
          <template v-else>
            <p class="lunar">{{ lunar + '   ·   ' + weekend }}</p>
            <dl>
              <dt class="good">{{ en ? 'Favorable' : '宜' }}</dt>
              <dd>{{ info.good_actions.join('   ') || (en ? 'None listed' : '暂无记录') }}</dd>
              <dt>{{ en ? 'Avoid' : '忌' }}</dt>
              <dd>{{ info.bad_actions.join('   ') || (en ? 'None listed' : '暂无记录') }}</dd>
            </dl>
          </template>
        </section>
      </div>
    </dialog>
  </Teleport>
</template>
<style scoped>
.calendar-tool {
  border: 0;
  padding: 0;
  margin: auto;
  max-width: none;
  max-height: calc(100dvh - 24px);
  width: min(556px, 100% - 24px);
  color: var(--ink);
  background: #fffefc;
  border-radius: 12px;
  overscroll-behavior: contain;
  font: 400 var(--text-body) / 24px var(--sans);
}
.dark .calendar-tool {
  background: var(--paper);
}
.dark .calendar-tool img {
  filter: brightness(1.8);
}
.calendar-tool::backdrop {
  background: rgb(25 24 21 / 28%);
}
.panel {
  padding: 30px 32px;
  display: grid;
  gap: 16px;
}
header,
.month,
.date,
.state {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
header {
  min-height: 40px;
}
h2 {
  font: 700 var(--text-title) / 40px var(--serif);
}
h3 {
  font: 700 20px/30px var(--serif);
}
.month {
  height: 36px;
}
.icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 44px;
  height: 44px;
}
.close {
  margin-right: -11px;
  margin-block: -3px;
}
.prev {
  margin-left: -13px;
}
.next {
  margin-right: -13px;
}
.days {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 38px));
  /* Share the five-week design height across four, five or six weeks.
     The month arrows stay under the pointer as the grid changes. */
  height: 248px;
  grid-auto-rows: minmax(0, 1fr);
  align-items: center;
  justify-content: space-between;
  gap: 4px 0;
}
.days span {
  display: grid;
  place-items: center;
  height: min(100%, 38px);
}
.weekday,
.lunar,
.state {
  color: var(--muted);
  font-size: var(--text-meta);
  line-height: 22px;
}
.days span[aria-current] {
  justify-self: center;
  aspect-ratio: 1;
  max-width: 100%;
  color: white;
  background: #ac321d;
  border-radius: 50%;
}
.almanac {
  display: grid;
  gap: 10px;
  padding-top: 16px;
  border-top: 1px solid var(--rule);
  min-height: 151px;
}
.date {
  min-height: 30px;
}
h4,
dd,
.lunar {
  white-space: pre-wrap;
}
h4,
dt {
  font-size: var(--text-body);
  line-height: 26px;
  font-weight: 500;
}
.almanac button,
.weekend,
.good {
  color: var(--accent);
}
.almanac button {
  font-size: var(--text-meta);
  min-height: 40px;
  margin-block: -5px;
  white-space: nowrap;
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 10px 18px;
  align-items: baseline;
}
dt {
  color: var(--muted);
}
.state {
  min-height: 94px;
  justify-content: center;
  gap: 10px;
}
.spinner {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid var(--rule);
  border-top-color: var(--accent);
  animation: spin 0.7s linear infinite;
}
button:hover {
  text-decoration: underline;
}
@media (max-width: 760px) {
  .calendar-tool {
    border-radius: 14px;
  }
  .panel {
    padding: 22px 20px;
  }
  header {
    min-height: 38px;
  }
  h2 {
    line-height: 34px;
  }
}
@media (max-width: 330px) {
  .panel {
    padding-inline: 14px;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .calendar-tool[open] {
    animation: enter 0.2s cubic-bezier(0.2, 0.75, 0.3, 1);
  }
  .calendar-tool::backdrop,
  .days {
    animation: fade 0.16s ease-out;
  }
}
@media (prefers-reduced-motion: reduce) {
  .spinner {
    animation: none;
  }
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes fade {
  from {
    opacity: 0;
  }
}
@keyframes enter {
  from {
    transform: translateY(8px);
    opacity: 0;
  }
}
</style>
