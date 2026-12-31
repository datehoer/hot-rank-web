<script setup lang="ts">
import { computed, ref, shallowRef, watch, nextTick } from 'vue'
import { CheckIcon } from '@heroicons/vue/24/outline'
import { useI18n } from 'vue-i18n'
import { feedbackUrl, useReaderText } from './readerText'
import ReaderHeader from './ReaderHeader.vue'
import BoardSort from './BoardSort.vue'
import CalendarTool from './CalendarTool.vue'
import RssTool from './RssTool.vue'
import MusicTool from './MusicTool.vue'
import DisplaySettings from './DisplaySettings.vue'
import ToolSheet from './ToolSheet.vue'
import type { HotSection } from '@/api/hotRank'
import AgentAssistant from '@/components/AgentAssistant.vue'
import ReaderStatus from './ReaderStatus.vue'
import ReaderNews from './ReaderNews.vue'
import { category, categories, loadBoards, normalizeBoards } from './feed'

import RankingColumn from './RankingColumn.vue'
import ReaderTools from './ReaderTools.vue'
import { resolvePressPage, switchPage, type PressPage } from './readerMotion'
import PressPreview from './PressPreview.vue'
import PressLibrary from './PressLibrary.vue'
import ReaderSubscription from './ReaderSubscription.vue'
import ReaderDialog, { type DialogEntry } from './ReaderDialog.vue'
import { useReaderLayout } from './readerLayout'
import ReaderRecovery from './ReaderRecovery.vue'
import { useReaderAccount, accountReady, viewer, recovery, refreshSession } from './readerAccount'
import { restoreCheckout } from './checkout'
import { newsletterEnabled, pilot, useIssueText, useLatestIssue } from './newsletter'
import BoardDetail from './BoardDetail.vue'
import './edition.css'

const props = defineProps<{ initial?: HotSection[] }>()
const browser = !import.meta.env.SSR
const { locale } = useI18n()
const { text, en } = useReaderText()
function toggleLanguage() {
  locale.value = en.value ? 'zh' : 'en'
}
watch(
  locale,
  () => {
    if (!browser) return
    document.documentElement.lang = en.value ? 'en' : 'zh-CN'
    document.title = text('HotDay 今日热榜', 'HotDay Hot Rank Feed')
  },
  { immediate: true },
)
const pressRoute = shallowRef<ReturnType<typeof resolvePressPage>>(null)
const press = computed(() => pressRoute.value?.page ?? null)
const pressKey = ref('')
const pressPart = ref('')
const { latest, refreshIssue } = useLatestIssue()
useReaderAccount()
const { order, hidden, following, maxColumns, wrap, dark, banner, syncState, retrySync } =
  useReaderLayout(locale)
const sheet = ref<DialogEntry>()
let checkoutResult: ReturnType<typeof restoreCheckout>
function display(entry: DialogEntry) {
  menuOpen.value = false
  panel.value = null
  sheet.value = entry
}
function openAccount() {
  display({ page: 'account' })
  // Refresh an existing snapshot in place, including remotely signed-out devices.
  if (viewer.value) void refreshSession()
}
function dismissSheet() {
  sheet.value = undefined
  if (/^#live\/(subscribe|manage|login)\/?$/.test(location.hash))
    history.replaceState(history.state, '', '#live')
}
const { label, date, count } = useIssueText()
watch(press, (page) => {
  if (!page || page === 'read' || page === 'subscribe') void refreshIssue()
})
const tools = ref<InstanceType<typeof ReaderTools>>()
const menuOpen = ref(false)
const startIndex = ref(0)
const columnMemory = new Map<string, { top: number; limit: number }>()
// Reuse readers only when traversing their own history entry.
const readingKey = ref(0)
let nextReadingKey = 0
const tab = ref('全部')

const live = shallowRef<HotSection[]>(props.initial ?? [])
const names = computed(() => live.value.map((board) => board.name))
const counts = computed(() =>
  Object.fromEntries(live.value.map((board) => [board.name, board.data.length])),
)
const sections = computed(() => {
  const map = new Map(live.value.map((board) => [board.name, board]))
  const skip = new Set(hidden.value)
  const result: HotSection[] = []
  for (const name of [...order.value, ...map.keys()]) {
    const board = map.get(name)
    if (board && !skip.has(name)) result.push(board)
    map.delete(name)
  }
  return result
})
function saveOrder(next: string[], excluded: string[]) {
  order.value = next
  hidden.value = excluded
  panel.value = null
  if (selectedName.value && excluded.includes(selectedName.value)) goHome()
}
function saveDisplay(columns: number, multiline: boolean, night: boolean) {
  maxColumns.value = columns
  wrap.value = multiline
  dark.value = night
  panel.value = null
}
let displayFromAccount = false
async function cancelDisplay() {
  panel.value = null
  await nextTick()
  if (displayFromAccount) display({ page: 'account' })
  else tools.value?.reopen()
}
const busy = ref(false)
const failed = ref(false)
const panel = ref<'manage' | 'calendar' | 'music' | 'rss' | 'sort' | 'display' | null>(null)
watch(
  () => viewer.value?.reader_key ?? recovery.value?.readerKey,
  (owner, previous) => {
    if (previous || owner) {
      if (panel.value && ['manage', 'sort', 'display'].includes(panel.value)) panel.value = null
      columnMemory.clear()
    }
  },
)
watch(recovery, (next, old) => {
  if (old && !next && !viewer.value && sheet.value?.page === 'account') dismissSheet()
})
function displaySettings(fromAccount = false) {
  displayFromAccount = fromAccount
  panel.value = 'display'
}
function accountSettings(tool: 'manage' | 'display' | 'sort') {
  dismissSheet()
  if (tool === 'manage') manage()
  else if (tool === 'display') displaySettings(true)
  else panel.value = tool
}

const selectedName = ref('')
const selected = computed(() => sections.value.find((s) => s.name === selectedName.value))
const newsPage = ref(false)
const inner = computed(() => !!press.value || !!selected.value || newsPage.value)
function navigate(path: string) {
  if (pilot) {
    if (path === '/manage' || path === '/login') return display({ page: 'account' })
    if (path === '/subscribe')
      return display({ page: viewer.value?.membership?.tier === 'pro' ? 'account' : 'plans' })
    if (path === '/read' || path.startsWith('/issue/'))
      return display({ page: 'preview', entry: path.split('/')[2] })
    if (path.startsWith('/archive'))
      return display({ page: 'archive', entry: path.split('/')[2], before: path.split('/')[3] })
  }
  const hash = '#live' + path
  if (location.hash === hash || (!location.hash && !path)) {
    toTop()
    return
  }
  history.replaceState(
    { ...history.state, readerY: window.scrollY, readingKey: readingKey.value },
    '',
  )
  history.pushState(
    {
      readerDepth: (history.state?.readerDepth ?? 0) + 1,
      readerTab: path ? tab.value : '全部',
      fromPage: press.value,
      mailFromRead: press.value === 'mail' && history.state?.fromPage === 'read',
    },
    '',
    hash,
  )
  setRoute()
}
function openPress(page: PressPage) {
  // Reuse the previous issue/story when the two link to each other.
  if (history.state?.fromPage === page && page !== 'read') return history.back()
  navigate('/' + page)
}
function back() {
  if (press.value === 'story' && history.state?.fromPage === 'mail') {
    if (history.state.mailFromRead) history.go(-2)
    else {
      history.replaceState(null, '', '#live/read')
      setRoute()
    }
    return
  }
  if (history.state?.readerDepth) history.back()
  else {
    if (press.value !== 'story' && press.value !== 'mail') return goHome()
    history.replaceState(null, '', '#live/read')
    setRoute()
  }
}
function goHome() {
  history.replaceState(null, '', '#live')
  if (!inner.value && tab.value === '全部') {
    columnMemory.clear()
    document.querySelectorAll('.rank-column ol').forEach((list) => {
      list.scrollTop = 0
    })
  }
  if (failed.value) void refresh()
  setRoute(false, true)
}
function restorePressPosition() {
  const saved = history.state?.readerY
  if (press.value && saved > 0 && window.scrollY < saved)
    window.scrollTo({ top: saved, behavior: 'instant' })
}
function openNews() {
  navigate('/news')
}
function ask(index: number) {
  const board = selected.value
  const item = board?.data[index]
  if (board && item)
    assistant.value?.openForTopic({
      title: item.hot_label,
      rank: index + 1,
      source: board.name,
      url: item.hot_url,
    })
}

const assistant = ref<InstanceType<typeof AgentAssistant>>()
const search = ref('')
watch(
  dark,
  (value) => {
    if (!browser) return
    document.documentElement.classList.toggle('dark', value)
    document.documentElement.style.colorScheme = value ? 'dark' : 'light'
  },
  { immediate: true },
)

function toTop() {
  window.scrollTo(0, 0)
}
function chooseCategory(name: string) {
  panel.value = null
  navigate(name === '全部' ? '' : '/category/' + categories.indexOf(name))
}
let depth = 0
function setRoute(initial = false, home = false) {
  const [name, subpage, key, position] = location.hash.slice(1).split('/')
  if (pilot && name === 'live' && !key && ['login', 'manage', 'subscribe'].includes(subpage)) {
    display({ page: subpage === 'subscribe' ? 'plans' : 'account', returning: checkoutResult })
    checkoutResult = undefined
    return
  }
  sheet.value = undefined
  const page = resolvePressPage(subpage)
  // Resolve old design bookmarks to the live reader. Keep links to real sections.
  const known = page || subpage === 'news' || subpage === 'board' || subpage === 'category'
  if (location.hash && (name !== 'live' || (subpage && !known))) {
    const path = known ? location.hash.slice(name.length + 1) : ''
    history.replaceState(history.state, '', '#live' + path)
  }
  const returning = (history.state?.readerDepth ?? 0) < depth || home
  depth = history.state?.readerDepth ?? 0
  let board = ''
  if (subpage === 'board' && key) {
    try {
      board = decodeURIComponent(key)
    } catch {
      /* ignore invalid bookmarks */
    }
  }
  const currentTab =
    subpage === 'category' ? categories[Number(key)] : subpage ? history.state?.readerTab : '全部'
  const entryKey = history.state?.readingKey ?? ++nextReadingKey
  nextReadingKey = Math.max(entryKey, nextReadingKey)
  const apply = () => {
    readingKey.value = entryKey
    tab.value = !home && categories.includes(currentTab) ? currentTab : '全部'
    menuOpen.value = false
    selectedName.value = board
    startIndex.value = Math.max(0, Number(position) || 0)
    newsPage.value = subpage === 'news'
    pressRoute.value = page
    pressKey.value = key || ''
    pressPart.value = position || ''
    panel.value = null
  }
  if (initial) apply()
  else switchPage(apply, home ? 0 : (history.state?.readerY ?? 0), returning)
}
if (browser) {
  if (newsletterEnabled) checkoutResult = restoreCheckout()
  history.scrollRestoration = 'manual'
  setRoute(true)
  window.addEventListener('hashchange', () => setRoute())
}
const updated = computed(() =>
  live.value
    .reduce((last, section) => {
      const time = section.insert_time || ''
      return time > last ? time : last
    }, '')
    .slice(11, 16),
)
const visible = computed(() => {
  if (tab.value === '关注' && !order.value.length) {
    const byName = new Map(sections.value.map((board) => [board.name, board]))
    return following.value.flatMap((name) => byName.get(name) ?? [])
  }
  return sections.value.filter(
    (section) =>
      tab.value === '全部' ||
      (tab.value === '关注'
        ? following.value.includes(section.name)
        : category(section.name) === tab.value),
  )
})
const matches = computed(() =>
  sections.value.filter((s) => s.name.toLowerCase().includes(search.value.trim().toLowerCase())),
)

async function refresh(direct = false) {
  if (busy.value) return
  busy.value = true
  failed.value = false
  try {
    live.value = await loadBoards(!direct && !!props.initial?.length)
    try {
      sessionStorage.setItem('demo-boards', JSON.stringify(live.value))
    } catch {
      /* Cache is optional. */
    }
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
function restoreBanner() {
  if (inner.value || tab.value !== '全部') goHome()
  banner.value = true
  panel.value = null
  toTop()
}
function reloadBoards() {
  panel.value = null
  void refreshIssue()
  void refresh(true)
}
if (browser) {
  if (!live.value.length) {
    try {
      const boards = JSON.parse(sessionStorage.getItem('demo-boards') || 'null')
      if (Array.isArray(boards)) live.value = normalizeBoards(boards)
    } catch {
      /* Ignore malformed caches. */
    }
  }
  void refresh()
}

function openBoard(section: HotSection) {
  navigate('/board/' + encodeURIComponent(section.name))
}
function follow(name: string) {
  following.value = following.value.includes(name)
    ? following.value.filter((n) => n !== name)
    : [...following.value, name]
}
async function showAI() {
  panel.value = null
  await nextTick()
  assistant.value?.open()
}
function manage() {
  search.value = ''
  panel.value = 'manage'
}
</script>

<template>
  <div class="edition" :class="{ inner, 'in-english': en, wrap }">
    <ReaderHeader
      :active="newsPage ? 'news' : press ? 'read' : null"
      :tab="tab"
      :updated="updated"
      :busy="busy"
      :menu-open="menuOpen"
      @account="openAccount"
      @home="goHome"
      @category="chooseCategory"
      @press="openPress"
      @menu="tools?.toggle($event)"
      @assistant="showAI"
      @news="openNews"
    />
    <PressLibrary
      v-if="pressRoute?.view === 'publication'"
      :key="pressRoute.page + readingKey"
      :page="pressRoute.page"
      :entry="pressKey"
      :before="pressPart"
      :latest="latest"
      @navigate="navigate"
      @retry="refreshIssue"
      @ready="restorePressPosition"
      @close="back"
    />
    <ReaderSubscription
      v-else-if="pressRoute?.view === 'subscription'"
      :key="pressRoute.page + readingKey"
      :page="pressRoute.page"
      :token="pressKey"
      :selection="pressPart"
      @manage="setRoute()"
      :latest="latest"
      @navigate="navigate"
      @retry="refreshIssue"
      @close="back"
    />
    <PressPreview
      v-else-if="pressRoute?.view === 'sample'"
      @mail-ready="restorePressPosition"
      :page="pressRoute.page"
      @navigate="openPress"
      @close="back"
    />
    <KeepAlive :max="2">
      <ReaderNews v-if="newsPage" :key="readingKey" @close="back" />
    </KeepAlive>
    <KeepAlive :max="4">
      <BoardDetail
        :key="readingKey"
        v-if="selected"
        :section="selected"
        :start-index="startIndex"
        :followed="following.includes(selected.name)"
        @ask="ask"
        @follow="follow(selected.name)"
        @close="back"
      />
    </KeepAlive>
    <main v-show="!inner" :aria-busy="busy">
      <ReaderStatus
        v-if="!live.length"
        :state="failed ? 'failed' : 'loading'"
        @retry="reloadBoards"
      />
      <template v-else>
        <p v-if="failed" role="alert">
          {{
            text(
              '更新失败，正在显示上次的榜单。',
              'Could not update. Showing the last available rankings. ',
            )
          }}<button @click="reloadBoards">{{ text('重试', 'Retry') }}</button>
        </p>
        <aside
          v-if="banner && tab === '全部'"
          class="issue-strip"
          :aria-label="
            newsletterEnabled
              ? text('全球早晚刊', 'Daily editions')
              : text('往期选读', 'From the archive')
          "
        >
          <button v-if="!newsletterEnabled" class="teaser" @click="openPress('read')">
            <span>{{ text('往期选读 · 013', 'Archive · 013') }}</span>
            <strong class="desktop-only">{{
              text(
                '探测器从弯月形的地球上看见海面闪光',
                'A spacecraft spots sunlight glinting on Earth’s ocean',
              )
            }}</strong>
            <strong class="phone-only">{{
              text('从太空看海面闪光', 'Ocean glint from space')
            }}</strong>
          </button>
          <button
            v-else-if="latest.status === 'ready'"
            class="teaser"
            :title="latest.value.summary"
            @click="openPress('read')"
          >
            <img
              v-if="latest.value.cover"
              class="teaser-cover"
              :key="latest.value.id"
              :src="latest.value.cover"
              alt=""
              @error="($event.target as HTMLImageElement).hidden = true"
            />
            <span>{{ label(latest.value.slot) }} · {{ latest.value.number }}</span>
            <strong lang="zh-CN">{{ latest.value.title }}</strong>
            <small class="desktop-only">
              {{ date(latest.value.date) }} · {{ count(latest.value) }}
            </small>
          </button>
          <span v-else-if="latest.status === 'loading'" role="status">{{
            text('正在读入最新一期…', 'Loading latest issue…')
          }}</span>
          <button v-else class="teaser" @click="refreshIssue">
            {{
              latest.code === 404
                ? text('暂无刊物，刷新', 'No issues yet · Refresh')
                : text('刊物加载失败，重试', 'Could not load · Retry')
            }}
          </button>
          <div class="issue-buttons">
            <a
              v-if="newsletterEnabled && latest.status === 'ready'"
              class="desktop-only"
              :href="latest.value.items[0].sources[0].url"
              target="_blank"
              rel="noopener noreferrer"
              >{{ text('原文 ↗', 'Source ↗') }}</a
            >
            <button
              v-if="!newsletterEnabled || latest.status === 'ready'"
              class="try"
              @click="openPress('read')"
            >
              {{
                pilot && viewer?.membership?.tier !== 'pro'
                  ? text('试读', 'Preview')
                  : text('阅读', 'Read')
              }}<span aria-hidden="true">→</span>
            </button>
            <button
              v-if="pilot && accountReady && viewer?.membership?.tier !== 'pro'"
              data-action="open-subscription"
              class="open-subscription"
              aria-haspopup="dialog"
              @click="
                viewer?.membership?.pending
                  ? display({ page: 'account', section: 'billing' })
                  : navigate('/subscribe')
              "
            >
              {{
                viewer?.membership?.pending
                  ? text('继续付款', 'Checkout')
                  : text('订阅', 'Subscribe')
              }}
            </button>
            <button
              class="dismiss"
              :aria-label="text('关闭横幅', 'Dismiss banner')"
              @click="banner = false"
            >
              <img width="18" height="18" src="./art/XMark.svg" alt="" />
            </button>
          </div>
        </aside>
        <ReaderStatus
          v-if="!visible.length"
          :state="
            busy ? 'loading' : !sections.length ? 'hidden' : tab === '关注' ? 'following' : 'empty'
          "
          @follow="manage"
          @sort="panel = 'sort'"
          @all="chooseCategory('全部')"
        />
        <div
          v-else
          class="platforms-grid"
          :class="{ 'custom-columns': maxColumns > 0 }"
          :style="maxColumns ? { '--columns': maxColumns } : undefined"
        >
          <RankingColumn
            v-for="board in visible"
            :key="tab + board.name"
            :board="board"
            :memory="columnMemory"
            :scope="tab"
            :wrap="wrap"
            @open="openBoard(board)"
          />
        </div>
        <footer v-if="visible.length" class="edition-end">
          <div v-if="tab !== '全部'" class="category-end">
            <template v-if="tab === '关注'">
              <span>{{
                text('已关注 ' + visible.length + ' 个平台', visible.length + ' followed')
              }}</span>
              <button @click="manage">{{ text('管理关注', 'Manage following') }}</button>
            </template>
            <template v-else>
              <span>{{
                text(tab + ' · ' + visible.length + ' 个平台', visible.length + ' platforms')
              }}</span>
              <button @click="chooseCategory('全部')">
                {{ text('全部平台', 'All platforms') }}
              </button>
            </template>
          </div>
          <nav :aria-label="text('页脚', 'Footer')">
            <button class="press-link" @click="openPress('read')">
              {{ text('全球早晚刊', 'Daily editions') }}
            </button>
            <button @click="panel = 'rss'">{{ text('热榜 RSS', 'RSS feeds') }}</button>
            <a :href="feedbackUrl" target="_blank" rel="noopener noreferrer">
              {{ text('意见反馈', 'Feedback') }} ↗
            </a>
          </nav>
        </footer>
      </template>
    </main>
  </div>
  <ReaderDialog
    v-if="sheet && (sheet.page !== 'account' || accountReady)"
    :sync-state="syncState"
    @retry-sync="retrySync"
    @settings="accountSettings"
    :key="sheet.page"
    :start="sheet"
    :latest="latest"
    @close="dismissSheet"
    @retry="refreshIssue"
  />
  <ReaderTools
    v-if="browser"
    ref="tools"
    v-model:expanded="menuOpen"
    v-model:dark="dark"
    :updated="updated"
    :busy="busy"
    :can-restore="!banner"
    :following="following"
    @display="displaySettings()"
    @sort="panel = 'sort'"
    @music="panel = 'music'"
    @rss="panel = 'rss'"
    @calendar="panel = 'calendar'"
    @language="toggleLanguage"
    @news="openNews"
    @refresh="reloadBoards"
    @restore="restoreBanner"
    @assistant="showAI"
    @follow="manage"
    @read="openPress('read')"
  />
  <CalendarTool v-if="panel === 'calendar'" @close="panel = null" />
  <MusicTool v-if="panel === 'music'" @close="panel = null" />
  <RssTool v-if="panel === 'rss'" @close="panel = null" />
  <BoardSort
    v-if="panel === 'sort'"
    :names="names"
    :order="order"
    :hidden="hidden"
    :loading="busy"
    :counts="counts"
    @save="saveOrder"
    @close="panel = null"
  />
  <DisplaySettings
    v-if="panel === 'display'"
    :columns="maxColumns"
    :wrap="wrap"
    :dark="dark"
    @save="saveDisplay"
    @cancel="cancelDisplay"
    @close="panel = null"
  />
  <ToolSheet
    v-if="panel === 'manage'"
    :title="text('管理关注', 'Manage following')"
    @close="panel = null"
  >
    <input
      v-model="search"
      type="search"
      class="platform-search"
      :placeholder="text('搜索平台', 'Search platforms')"
      :aria-label="text('搜索平台', 'Search platforms')"
    />
    <p v-if="!matches.length" class="notice">{{ text('没有找到平台', 'No platforms found') }}</p>
    <div v-else class="choices">
      <button
        v-for="s in matches"
        :key="s.name"
        :aria-pressed="following.includes(s.name)"
        @click="follow(s.name)"
      >
        {{ s.name }} <CheckIcon v-if="following.includes(s.name)" />
      </button>
    </div>
  </ToolSheet>
  <AgentAssistant editorial v-if="browser" ref="assistant" />
  <ReaderRecovery v-if="recovery" />
</template>
