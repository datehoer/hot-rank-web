<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { getHotRank, getYellowCalendar, getTodayTopNews, refresh } from '@/api/hotRank'
import type { HotItem, HotSection, TodayNewsItem, YellowCalendarData } from '@/api/hotRank'
import DOMPurify from 'dompurify'
import AppDialog from '@/components/AppDialog.vue'
import ToolButton from '@/components/ToolButton.vue'
import { safeExternalUrl } from '@/utils/safeAgentContent'
import CalendarModal from '@/components/CalendarModal.vue'
import MusicPlayerModal from '@/components/MusicPlayerModal.vue'
import RssMenu from '@/components/RssMenu.vue'
import SortSettingsModal from '@/components/SortSettingsModal.vue'
import TodayNewsModal from '@/components/TodayNewsModal.vue'
import AgentAssistant from '@/components/AgentAssistant.vue'
import {
  AdjustmentsHorizontalIcon,
  CalendarDaysIcon,
  BellIcon,
  ChatBubbleOvalLeftEllipsisIcon,
  LanguageIcon,
  MusicalNoteIcon,
  RocketLaunchIcon,
  Bars3BottomLeftIcon,
  EyeIcon,
  EyeSlashIcon,
  MoonIcon,
  SunIcon,
} from '@heroicons/vue/16/solid'
import { useI18n } from 'vue-i18n'
import MarkdownIt from 'markdown-it'
import { useHead } from '@vueuse/head'

const { t, tm, locale } = useI18n()
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)')
const md = new MarkdownIt({ html: false })
useHead(
  computed(() => ({
    htmlAttrs: { lang: locale.value === 'zh' ? 'zh-CN' : 'en' },
    title: t('app.pageTitle'),
    script: [
      {
        src: 'https://umami.datehoer.com/script.js',
        defer: true,
        'data-website-id': '89135d8e-bd6e-43f7-8a2e-5e60a64db4de',
      },
    ],
    meta: [{ name: 'description', content: t('app.description') }],
  })),
)
// 弹窗状态
const showSortModal = ref(false)
const showCalendarModal = ref(false)
const showMusicPlayer = ref(false)
const showNewsModal = ref(false)
const newsLoading = ref(false)
const newsError = ref<string | null>(null)
const todayNews = ref<TodayNewsItem[]>([])
const agentAssistant = ref<InstanceType<typeof AgentAssistant> | null>(null)

const showColumns = ref(false)
const inputCols = ref(3)
const isWrap = ref(false)

const isDark = ref(document.documentElement.classList.contains('dark'))

// 日历相关状态
const currentDate = ref(new Date())
const selectedMonth = ref(new Date())

// 手动排序的板块顺序
const manualSectionOrder = ref<string[]>([])

// 布局相关状态
const layout = ref(3)

// 响应式数据
const data = ref<HotSection[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

// 黄历数据
const yellowCalendarData = ref<YellowCalendarData | null>(null)
const yellowCalendarLoading = ref(false)
const yellowCalendarError = ref<string | null>(null)

// 日历
const daysUntilWeekend = computed(() => {
  const day = currentDate.value.getDay()
  return day === 0 ? 0 : 6 - day
})

// 本地存储的键名
const STORAGE_KEY = 'hotrank-section-order'
const STORAGE_KEY_HIDDEN = 'hotrank-hidden-sections'
const STORAGE_KEY_LAYOUT = 'hotrank-layout-type'
const STORAGE_KEY_THEME = 'hotrank-theme'
const STORAGE_KEY_WRAP = 'hotrank-wrap'

// 日历相关函数
const weekDays = computed(() => {
  const days = tm('app.weekDays')
  return Array.isArray(days) ? days : ['日', '一', '二', '三', '四', '五', '六']
})
const monthNames = computed(() => {
  const months = tm('app.monthNames')
  return Array.isArray(months)
    ? months
    : [
        '一月',
        '二月',
        '三月',
        '四月',
        '五月',
        '六月',
        '七月',
        '八月',
        '九月',
        '十月',
        '十一月',
        '十二月',
      ]
})

// 获取当月的所有日期
const calendarDays = computed(() => {
  const year = selectedMonth.value.getFullYear()
  const month = selectedMonth.value.getMonth()

  // 获取当月第一天
  const firstDay = new Date(year, month, 1)
  // 获取当月最后一天
  const lastDay = new Date(year, month + 1, 0)

  // 获取第一天是周几 (0-6, 周日为0)
  const firstDayOfWeek = firstDay.getDay()

  const days = []

  // 添加上个月的日期填充
  for (let i = firstDayOfWeek - 1; i >= 0; i--) {
    const date = new Date(year, month - 1, new Date(year, month, 0).getDate() - i)
    days.push({
      date: date.getDate(),
      isCurrentMonth: false,
      isToday: false,
      fullDate: date,
    })
  }

  // 添加当月的日期
  for (let day = 1; day <= lastDay.getDate(); day++) {
    const date = new Date(year, month, day)
    const isToday =
      date.getFullYear() === currentDate.value.getFullYear() &&
      date.getMonth() === currentDate.value.getMonth() &&
      date.getDate() === currentDate.value.getDate()

    days.push({
      date: day,
      isCurrentMonth: true,
      isToday,
      fullDate: date,
    })
  }

  // 添加下个月的日期填充 (确保总共6行42天)
  const remainingDays = 42 - days.length
  for (let day = 1; day <= remainingDays; day++) {
    const date = new Date(year, month + 1, day)
    days.push({
      date: day,
      isCurrentMonth: false,
      isToday: false,
      fullDate: date,
    })
  }

  return days
})

// 打开日历模态框
const openCalendarModal = () => {
  currentDate.value = new Date()
  selectedMonth.value = currentDate.value
  showCalendarModal.value = true
  fetchYellowCalendar()
}

// 关闭日历模态框
const closeCalendarModal = () => {
  showCalendarModal.value = false
}

// 打开音乐播放器
const openMusicPlayer = () => {
  showMusicPlayer.value = true
}

// 关闭音乐播放器
const closeMusicPlayer = () => {
  showMusicPlayer.value = false
}

function decodeUnicode(str: string): string {
  if (typeof str !== 'string') return ''
  try {
    return JSON.parse('"' + str + '"')
  } catch {
    return str
  }
}

// 打开今日要闻弹窗
const openNewsModal = async () => {
  showNewsModal.value = true
  newsLoading.value = true
  newsError.value = null
  try {
    const res = await getTodayTopNews()
    if (res.code === 200 && Array.isArray(res.data)) {
      expandedNews.value = []
      todayNews.value = res.data.map((item) => ({
        ...item,
        hot_url: safeExternalUrl(decodeUnicode(item.hot_url)) ?? '',
        hot_label: decodeUnicode(item.hot_label),
        hot_tag: decodeUnicode(item.hot_tag),
        hot_content: decodeUnicode(item.hot_content),
        content: DOMPurify.sanitize(md.render(decodeUnicode(item.content))),
      }))
    } else {
      newsError.value = res.msg || t('app.error')
    }
  } catch (error) {
    console.error('Error fetching news:', error)
    newsError.value = t('app.networkError')
  } finally {
    newsLoading.value = false
  }
}

const closeNewsModal = () => {
  showNewsModal.value = false
}

const expandedNews = ref<number[]>([])

const toggleNewsContent = (idx: number) => {
  if (expandedNews.value.includes(idx)) {
    expandedNews.value = expandedNews.value.filter((i) => i !== idx)
  } else {
    expandedNews.value.push(idx)
  }
}

// 切换月份
const previousMonth = () => {
  selectedMonth.value = new Date(
    selectedMonth.value.getFullYear(),
    selectedMonth.value.getMonth() - 1,
    1,
  )
}

// 切换语言
const toggleLang = () => {
  locale.value = locale.value === 'zh' ? 'en' : 'zh'
  localStorage.setItem('locale', locale.value)
}

const nextMonth = () => {
  selectedMonth.value = new Date(
    selectedMonth.value.getFullYear(),
    selectedMonth.value.getMonth() + 1,
    1,
  )
}

// 跳转到今天
const goToToday = () => {
  currentDate.value = new Date()
  selectedMonth.value = currentDate.value
}

// 刷新按钮点击
const refreshing = ref(false)
const onRefresh = async () => {
  refreshing.value = true
  try {
    await refresh()
    await fetchHotRank()
  } catch (e) {
    console.error('Failed to refresh data:', e)
    error.value = t('app.networkError')
  } finally {
    refreshing.value = false
  }
}

// 获取黄历数据
const fetchYellowCalendar = async () => {
  yellowCalendarLoading.value = true
  yellowCalendarError.value = null

  try {
    const response = await getYellowCalendar()
    if (response.code === 200) {
      yellowCalendarData.value = response.data
    } else {
      yellowCalendarError.value = response.msg || t('app.almanacError')
    }
  } catch (err) {
    console.error('Failed to get almanac data:', err)
    yellowCalendarError.value = t('app.networkError')
  } finally {
    yellowCalendarLoading.value = false
  }
}

// 保存排序到本地存储
const saveSectionOrder = () => {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(manualSectionOrder.value))
    localStorage.setItem(STORAGE_KEY_HIDDEN, JSON.stringify(hiddenSections.value))
  } catch (err) {
    console.warn('保存排序到本地存储失败:', err)
  }
}

// 从本地存储读取排序
const loadSectionOrder = (key: string): unknown[] => {
  try {
    const saved = localStorage.getItem(key)
    const values = saved ? JSON.parse(saved) : []
    return Array.isArray(values) ? values : []
  } catch (err) {
    console.warn('从本地存储读取排序失败:', err)
    return []
  }
}

const hiddenSections = ref(
  loadSectionOrder(STORAGE_KEY_HIDDEN).filter((name): name is string => typeof name === 'string'),
)

// 根据保存的排序和当前数据计算新的排序
const calculateSectionOrder = (currentData: HotSection[], savedOrder: unknown[]) => {
  const available = new Set(currentData.map((section) => section.name))
  for (const name of hiddenSections.value) available.delete(name)
  const orderedNames: string[] = []
  for (const item of savedOrder) {
    // Older versions stored numeric indices or labels with a country suffix.
    const label = typeof item === 'number' ? currentData[item]?.name : item
    if (typeof label !== 'string') continue
    const plain = label.replace(/（(?:加拿大|德国|韩国|澳大利亚|新西兰)[^（）]*）$/, '')
    const name = available.has(plain) ? plain : label
    if (available.delete(name)) orderedNames.push(name)
  }
  return [...orderedNames, ...available]
}

function storyUrl(source: string, url: string) {
  // Hacker News discussions use relative item links in the feed.
  if (source === 'News Yc' && /^item\?id=\d+$/.test(url))
    return 'https://news.ycombinator.com/' + url
  return safeExternalUrl(url) ?? ''
}

// 获取热门排行榜数据
const fetchHotRank = async () => {
  loading.value = true
  error.value = null

  try {
    const response = await getHotRank()
    if (response.code === 200) {
      const filteredData = response.data.filter((item) => item && Array.isArray(item.data))
      data.value = filteredData.map((section) => ({
        ...section,
        data: section.data.map((item) => ({
          ...item,
          hot_url: storyUrl(section.name, item.hot_url),
        })),
      }))

      const savedOrder = loadSectionOrder(STORAGE_KEY)
      manualSectionOrder.value = calculateSectionOrder(filteredData, savedOrder)

      saveSectionOrder()
    } else {
      error.value = response.msg || t('app.error')
    }
  } catch (err) {
    console.error('Failed to get hot rank data:', err)
    error.value = t('app.networkError')
  } finally {
    loading.value = false
  }
}

// 按手动排序顺序的数据
const sectionsByName = computed(() => new Map(data.value.map((section) => [section.name, section])))
const sortedData = computed(() =>
  manualSectionOrder.value
    .map((name) => sectionsByName.value.get(name))
    .filter((section): section is HotSection => !!section),
)
const nonEmptySections = computed(() =>
  sortedData.value.filter((section) => section.data.length > 0),
)

// 打开排序弹窗
const openSortModal = () => {
  showSortModal.value = true
}

// 关闭排序弹窗
const closeSortModal = () => {
  showSortModal.value = false
}

// 重置排序
const resetSort = () => {
  hiddenSections.value = []
  manualSectionOrder.value = Array.from(sectionsByName.value.keys())
  saveSectionOrder()
}

// 拖拽相关函数
const draggedIndex = ref(-1)

const onDragStart = (event: DragEvent, index: number) => {
  if (!event.dataTransfer) return
  draggedIndex.value = index
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', index.toString())
}

const onDragOver = (event: DragEvent) => {
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
}

const onDrop = (event: DragEvent, targetIndex: number) => {
  event.preventDefault()
  event.stopPropagation()

  moveSection(draggedIndex.value, targetIndex)
  draggedIndex.value = -1
}

function moveSection(from: number, to: number) {
  const order = manualSectionOrder.value
  if (from < 0 || from >= order.length || to < 0 || to >= order.length || from === to) return
  const [name] = order.splice(from, 1)
  order.splice(to, 0, name)
  saveSectionOrder()
}

const onDragEnd = () => {
  draggedIndex.value = -1
}

const onDragEnter = (event: DragEvent) => {
  event.preventDefault()
}

const onDragLeave = (event: DragEvent) => {
  event.preventDefault()
}

// 组件挂载时获取数据
onMounted(() => {
  const savedLayout = Number(localStorage.getItem(STORAGE_KEY_LAYOUT))
  if (Number.isInteger(savedLayout) && savedLayout >= 1 && savedLayout <= 6) {
    layout.value = savedLayout
  }
  isWrap.value = localStorage.getItem(STORAGE_KEY_WRAP) === 'true'
  systemTheme.addEventListener('change', syncTheme)
  window.addEventListener('storage', onStorage)
  fetchHotRank()
})

onBeforeUnmount(() => {
  systemTheme.removeEventListener('change', syncTheme)
  window.removeEventListener('storage', onStorage)
})

function onStorage(event: StorageEvent) {
  if (event.key === STORAGE_KEY_THEME || event.key === null) syncTheme()
}

function syncTheme() {
  const saved = localStorage.getItem(STORAGE_KEY_THEME)
  const scheme = saved === 'light' || saved === 'dark' ? saved : 'light dark'
  const meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]')
  if (meta) meta.content = scheme
  isDark.value = scheme === 'light dark' ? systemTheme.matches : scheme === 'dark'
  document.documentElement.classList.toggle('dark', isDark.value)
}

function toggleTheme() {
  const dark = !isDark.value
  if (dark === systemTheme.matches) localStorage.removeItem(STORAGE_KEY_THEME)
  else localStorage.setItem(STORAGE_KEY_THEME, dark ? 'dark' : 'light')
  syncTheme()
}

const toggleWrap = () => {
  isWrap.value = !isWrap.value
  localStorage.setItem(STORAGE_KEY_WRAP, isWrap.value.toString())
}

function openColumns() {
  inputCols.value = layout.value
  showColumns.value = true
}

function saveCols() {
  const n = Number(inputCols.value)
  layout.value = n
  localStorage.setItem(STORAGE_KEY_LAYOUT, n.toString())
  showColumns.value = false
}

const containerMaxW = computed(() => (layout.value > 3 ? 'max-w-none' : 'max-w-6xl'))

// 删除指定下标的板块
const removeSection = (idx: number) => {
  if (idx < 0 || idx >= manualSectionOrder.value.length) return
  hiddenSections.value.push(...manualSectionOrder.value.splice(idx, 1))
  saveSectionOrder()
}

const askAgentAboutTopic = (section: HotSection, item: HotItem, rank: number) => {
  agentAssistant.value?.openForTopic({
    title: item.hot_label,
    source: section.name,
    rank,
    url: item.hot_url,
  })
}
</script>

<template>
  <main
    class="mx-auto bg-white p-4 font-mono text-black sm:p-8 lg:p-10 dark:bg-gray-900 dark:text-white"
    :class="containerMaxW"
  >
    <div class="mb-4 flex min-h-10 items-center justify-between gap-2 sm:mb-8">
      <h1 class="text-2xl font-bold">{{ t('app.title') }}</h1>
      <AgentAssistant ref="agentAssistant" />
    </div>

    <div
      role="group"
      :aria-label="t('app.tools')"
      class="mb-6 flex flex-wrap justify-end gap-1 max-[520px]:grid max-[520px]:grid-cols-6 max-[520px]:justify-items-center"
    >
      <ToolButton :label="t('app.colCount')" aria-haspopup="dialog" @click="openColumns">
        <Bars3BottomLeftIcon />
      </ToolButton>
      <ToolButton :label="t('app.wrap')" :aria-pressed="isWrap" @click="toggleWrap">
        <EyeSlashIcon v-if="isWrap" />
        <EyeIcon v-else />
      </ToolButton>
      <ToolButton :label="t('app.todayNews')" aria-haspopup="dialog" @click="openNewsModal">
        <BellIcon />
      </ToolButton>
      <ToolButton :label="t('app.musicPlayer')" aria-haspopup="dialog" @click="openMusicPlayer">
        <MusicalNoteIcon />
      </ToolButton>
      <ToolButton
        :label="t('app.calendarAndAlmanac')"
        aria-haspopup="dialog"
        @click="openCalendarModal"
      >
        <CalendarDaysIcon />
      </ToolButton>
      <ToolButton :label="t('app.sort')" aria-haspopup="dialog" @click="openSortModal">
        <AdjustmentsHorizontalIcon />
      </ToolButton>
      <a
        class="tool-button"
        href="https://github.com/datehoer/hot-rank-web"
        title="GitHub"
        aria-label="GitHub"
        target="_blank"
        rel="noopener noreferrer"
      >
        <ChatBubbleOvalLeftEllipsisIcon />
      </a>
      <ToolButton :label="t('app.language')" @click="toggleLang">
        <LanguageIcon />
      </ToolButton>
      <RssMenu />
      <ToolButton
        :label="t('app.refresh')"
        :disabled="loading || refreshing"
        :aria-busy="refreshing"
        class="disabled:opacity-50"
        @click="onRefresh"
      >
        <RocketLaunchIcon />
      </ToolButton>
      <ToolButton :label="t('app.darkMode')" :aria-pressed="isDark" @click="toggleTheme">
        <SunIcon v-if="isDark" />
        <MoonIcon v-else />
      </ToolButton>
    </div>

    <AppDialog
      v-if="showColumns"
      :title="t('app.colCount')"
      class="max-w-sm"
      @close="showColumns = false"
    >
      <form class="space-y-3" @submit.prevent="saveCols">
        <label class="block" for="columns">{{ t('app.columnHelp') }} (1–6)</label>
        <input
          id="columns"
          v-model="inputCols"
          type="number"
          required
          min="1"
          max="6"
          step="1"
          autofocus
          class="w-full rounded border p-2 dark:border-gray-600 dark:bg-gray-900"
        />
        <button type="submit" class="w-full rounded bg-black p-2 text-white dark:bg-gray-700">
          {{ t('app.save') }}
        </button>
      </form>
    </AppDialog>

    <SortSettingsModal
      :show="showSortModal"
      :sections="sortedData"
      :dragged-index="draggedIndex"
      @close="closeSortModal"
      @reset="resetSort"
      @remove="removeSection"
      @move="moveSection"
      @drag-start="onDragStart"
      @drag-over="onDragOver"
      @drop="onDrop"
      @drag-end="onDragEnd"
      @drag-enter="onDragEnter"
      @drag-leave="onDragLeave"
    />

    <CalendarModal
      :show="showCalendarModal"
      :selected-month="selectedMonth"
      :month-names="monthNames"
      :week-days="weekDays"
      :calendar-days="calendarDays"
      :loading="yellowCalendarLoading"
      :error="yellowCalendarError"
      :calendar-data="yellowCalendarData"
      :days-until-weekend="daysUntilWeekend"
      @close="closeCalendarModal"
      @previous-month="previousMonth"
      @next-month="nextMonth"
      @today="goToToday"
      @retry="fetchYellowCalendar"
    />

    <MusicPlayerModal :show="showMusicPlayer" @close="closeMusicPlayer" />

    <TodayNewsModal
      :show="showNewsModal"
      :loading="newsLoading"
      :error="newsError"
      :news-items="todayNews"
      :expanded-items="expandedNews"
      @close="closeNewsModal"
      @retry="openNewsModal"
      @toggle="toggleNewsContent"
    />

    <!-- 加载状态 -->
    <div v-if="loading" role="status" class="text-center py-8">
      <div class="text-lg">{{ t('app.loading') }}</div>
    </div>

    <!-- 错误状态 -->
    <div v-else-if="error" role="alert" class="text-center py-8">
      <div class="text-red-600 mb-4">{{ error }}</div>
      <button
        @click="fetchHotRank"
        class="border px-4 py-2 hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
      >
        {{ t('app.reload') }}
      </button>
    </div>

    <!-- 数据展示 -->
    <div
      v-else-if="nonEmptySections.length"
      class="rank-grid grid"
      :style="{ '--columns': layout }"
    >
      <div v-for="section in nonEmptySections" :key="section.name" class="min-w-0 mb-6 sm:mb-12">
        <h2 class="break-words text-xl border-b border-black dark:border-gray-400 pb-1 font-bold">
          {{ section.name }}
        </h2>
        <div v-if="section.insert_time" class="text-sm text-gray-600 dark:text-gray-400 mt-1">
          <span class="mr-2"> {{ t('app.updateTime') }}: {{ section.insert_time }} </span>
          <span> {{ t('app.itemCount') }}: {{ section.data.length }} </span>
        </div>

        <ul :aria-label="section.name" class="mt-4 space-y-2 list-none overflow-y-auto max-h-80">
          <li
            v-for="(item, i) in section.data"
            :key="i"
            class="group flex justify-between items-center gap-3 rounded-sm px-1 hover:bg-gray-50 dark:hover:bg-gray-800"
            :title="item.hot_label"
          >
            <div :class="['min-w-0 flex-1', isWrap ? 'whitespace-normal break-words' : 'truncate']">
              <span class="font-mono text-sm inline-block w-10 text-left">#{{ i + 1 }}</span>
              <a
                :href="item.hot_url || undefined"
                class="border-b border-dashed border-black dark:border-gray-400 hover:underline"
                target="_blank"
                rel="noopener noreferrer"
              >
                {{ item.hot_label }}
              </a>
            </div>
            <button
              type="button"
              class="topic-agent-button shrink-0 opacity-0 group-hover:opacity-100 focus:opacity-100"
              :aria-label="`${t('app.askAi')} · ${item.hot_label}`"
              @click="askAgentAboutTopic(section, item, i + 1)"
            >
              {{ t('app.askAi') }}
            </button>
            <!-- <code class="ml-2 px-1 py-0.5 text-sm">
              {{ item.hot_value }}
            </code> -->
          </li>
        </ul>
      </div>
    </div>

    <!-- 空数据状态 -->
    <div v-else role="status" class="text-center py-8">
      <div class="text-gray-500 dark:text-gray-400">{{ t('app.noData') }}</div>
    </div>

    <hr class="mx-auto mb-20 mt-10 max-w-xs border-dashed border-gray-500" />
  </main>
</template>

<style scoped>
@media (min-width: 761px) {
  main:has(.agent-panel[open]) {
    padding-right: 508px;
    max-width: calc(72rem + 468px);
  }
}

/* Keep the saved column count as a ceiling, including when zoomed. */
.rank-grid {
  --gap: 2rem;
  --preferred: calc((100% + var(--gap)) / var(--columns) - var(--gap));
  gap: var(--gap);
  grid-template-columns: repeat(auto-fill, minmax(min(100%, max(16rem, var(--preferred))), 1fr));
}

/* Defer long lists after the first three rows, even at the six-column maximum. */
.rank-grid > div:nth-child(n + 19) {
  content-visibility: auto;
  contain-intrinsic-size: auto none auto 25rem;
}

.rank-grid a:focus-visible {
  outline-offset: -2px;
}

.topic-agent-button {
  border: 1px solid currentColor;
  border-radius: 4px;
  background: transparent;
  padding: 3px 7px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 11px;
  line-height: 1.4;
  transition:
    opacity 120ms ease,
    background-color 120ms ease;
}

.topic-agent-button:hover,
.topic-agent-button:focus-visible {
  background: #111;
  color: #fff;
  outline-offset: -2px;
}

:global(.dark) .topic-agent-button:hover,
:global(.dark) .topic-agent-button:focus-visible {
  background: #fff;
  color: #111827;
}

@media (hover: none) {
  .topic-agent-button {
    opacity: 1;
  }
}
</style>
