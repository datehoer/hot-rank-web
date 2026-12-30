<script setup lang="ts">
import { computed, nextTick, onMounted, ref, shallowRef, watch } from 'vue'
import { pressRequest, statusCode, useIssueText } from './newsletter'
import type { Issue, PublicationPage, Resource } from './newsletter'
import { useReaderText } from './readerText'
import IssueCover from './IssueCover.vue'
import './press-live.css'

const props = defineProps<{
  embedded?: boolean
  page: PublicationPage
  entry: string
  before: string
  latest: Resource<Issue>
}>()
const emit = defineEmits<{ close: []; navigate: [path: string]; retry: []; ready: [] }>()
const { text, en } = useReaderText()
const { stamp, count, label, date } = useIssueText()
const root = ref<HTMLElement>()
const archive = computed(() => props.page === 'archive')
const detail = computed(() => props.page === 'issue' || (props.embedded && !archive.value))
const filter = computed(() =>
  props.entry === 'morning' || props.entry === 'evening' ? props.entry : 'all',
)
const filters = ['all', 'morning', 'evening'] as const
type HistoryList = { issues: Issue[]; next: string | null }
const resource = shallowRef<Resource<HistoryList>>({ status: 'loading' })
const selected = computed(() => (props.page === 'read' ? props.latest : resource.value))
const issue = computed(() =>
  props.page === 'read'
    ? props.latest.status === 'ready'
      ? props.latest.value
      : null
    : resource.value.status === 'ready'
      ? resource.value.value.issues[0]
      : null,
)

async function load() {
  if (props.page === 'read') return emit('retry')
  resource.value = { status: 'loading' }
  try {
    if (archive.value) {
      const query = new URLSearchParams({ limit: '7' })
      if (filter.value !== 'all') query.set('slot', filter.value)
      if (props.before) query.set('before', props.before)
      resource.value = {
        status: 'ready',
        value: await pressRequest<HistoryList>('issues?' + query),
      }
    } else if (/^[1-9]\d*$/.test(props.entry)) {
      const edition = await pressRequest<Issue>('issues/' + props.entry)
      resource.value = { status: 'ready', value: { issues: [edition], next: null } }
    } else resource.value = { status: 'error', code: 404 }
  } catch (err) {
    resource.value = { status: 'error', code: statusCode(err) }
  }
}
onMounted(() => {
  if (!props.embedded) root.value?.focus({ preventScroll: true })
  if (props.page !== 'read') void load()
})
watch(selected, async (next, previous) => {
  if (previous.status !== 'loading' || next.status !== 'ready') return
  await nextTick()
  emit('ready')
})
function follow(event: MouseEvent, path: string) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  emit('navigate', path)
}
const unavailable = computed(() => {
  const status = selected.value
  if (status.status === 'error' && status.code === 410)
    return text('这一期已撤回。', 'This issue has been withdrawn.')
  if (status.status === 'error' && status.code === 404 && detail.value)
    return text('没有找到这一期。', 'This issue is unavailable.')
  if (status.status === 'error' && status.code !== 404)
    return text('暂时无法加载刊物。', 'Could not load the editions.')
  return text('暂无已发布的刊物。', 'No published issues yet.')
})
</script>

<template>
  <main
    ref="root"
    class="press-view press-live"
    tabindex="-1"
    :data-page="detail ? 'issue' : page"
    :lang="en ? 'en' : 'zh-CN'"
    @keydown.esc.stop="emit('close')"
  >
    <header v-if="!embedded" class="row spread">
      <h2 class="title">
        <button :aria-label="text('返回上一页', 'Go back')" @click="emit('close')">
          <img width="21" height="21" src="./press/imgArrowLeft.svg" alt="" />
        </button>
        {{ archive ? text('历史刊物', 'Archive') : text('全球早晚刊', 'Daily editions') }}
      </h2>
      <nav class="row caption">
        <a v-if="archive" href="#live/read" @click="follow($event, '/read')">{{
          text('最新一期', 'Latest issue')
        }}</a>
        <a v-else data-action="archive" href="#live/archive" @click="follow($event, '/archive')">{{
          text('历史刊物', 'Archive')
        }}</a>
        <a
          v-if="page !== 'read'"
          data-action="subscribe"
          class="accent"
          href="#live/subscribe"
          @click="follow($event, '/subscribe')"
          >{{ text('订阅方案', 'Subscribe') }}</a
        >
      </nav>
    </header>
    <nav v-if="archive" class="row filters" :aria-label="text('按刊次筛选', 'Filter by edition')">
      <a
        v-for="slot in filters"
        :key="slot"
        :aria-current="slot === filter ? 'page' : undefined"
        :href="'#live/archive/' + slot"
        @click="follow($event, '/archive/' + slot)"
        >{{ slot === 'all' ? text('全部', 'All') : label(slot) }}</a
      >
    </nav>
    <p v-if="selected.status === 'loading'" role="status" class="state">
      {{ text('正在读取刊物…', 'Loading editions…') }}
    </p>
    <section v-else-if="!issue" class="state" role="status">
      <p>{{ unavailable }}</p>
      <button
        v-if="detail && selected.status === 'error' && [404, 410].includes(selected.code)"
        @click="emit('navigate', '/read')"
      >
        {{ text('阅读最新一期', 'Read latest') }}
      </button>
      <button v-else @click="load">{{ text('重试', 'Retry') }}</button>
      <button
        v-if="page === 'read'"
        data-action="subscribe"
        @click="emit('navigate', '/subscribe')"
      >
        {{ text('订阅方案', 'Subscribe') }}
      </button>
    </section>
    <section v-else-if="archive && resource.status === 'ready'" class="archive">
      <a
        v-for="item in resource.value.issues"
        :key="item.id"
        class="entry"
        :href="'#live/issue/' + item.id"
        @click="follow($event, '/issue/' + item.id)"
      >
        <IssueCover :issue="item" />
        <div>
          <p class="accent">{{ stamp(item) }}</p>
          <h2 lang="zh-CN">{{ item.title }}</h2>
          <p class="caption">{{ count(item) }}</p>
        </div>
      </a>
      <nav class="row spread">
        <button v-if="before" @click="emit('navigate', '/archive/' + filter)">
          {{ text('回到最新', 'Newest') }}
        </button>
        <button
          v-if="resource.value.next"
          class="accent"
          @click="emit('navigate', '/archive/' + filter + '/' + resource.value.next)"
        >
          {{ text('更早的刊物 →', 'Older issues →') }}
        </button>
      </nav>
    </section>
    <article v-else class="read">
      <div class="feature">
        <a
          v-if="!detail"
          :aria-label="text('阅读本期', 'Read this issue')"
          class="cover"
          :href="'#live/issue/' + issue.id"
          @click="follow($event, '/issue/' + issue.id)"
        >
          <IssueCover :key="issue.id" :issue="issue" />
        </a>
        <IssueCover v-else class="cover" :issue="issue" />
        <div class="intro">
          <p class="accent">{{ stamp(issue) }}</p>
          <h1 class="headline" lang="zh-CN">{{ issue.title }}</h1>
          <p class="summary" lang="zh-CN">{{ issue.summary }}</p>
          <div class="row caption sources">
            <a
              v-for="s in issue.items[0].sources"
              :key="s.url"
              :href="s.url"
              target="_blank"
              rel="noopener noreferrer"
              >{{ s.name }} ↗</a
            >
          </div>
        </div>
      </div>
      <div class="issue-actions row spread">
        <p class="caption">{{ count(issue) }}</p>
        <nav class="row">
          <a
            v-if="!detail"
            data-action="read"
            class="accent"
            :href="'#live/issue/' + issue.id"
            @click="follow($event, '/issue/' + issue.id)"
            >{{ text('阅读本期', 'Read issue') }}</a
          >
          <a data-action="pdf" :href="issue.pdf" download>{{ text('下载 PDF', 'PDF') }}</a>
          <a
            v-if="!detail"
            data-action="subscribe"
            class="primary"
            href="#live/subscribe"
            @click="follow($event, '/subscribe')"
            >{{ text('订阅方案', 'Subscribe') }} →</a
          >
          <a
            v-else-if="!embedded"
            class="accent"
            :href="'/api/press/issues/' + issue.id + '/html'"
            target="_blank"
            rel="noopener noreferrer"
            >{{ text('邮件版 ↗', 'Email view ↗') }}</a
          >
        </nav>
      </div>
      <section v-if="issue.articles > 1" class="stories">
        <h2>{{ detail ? text('本期简报', 'Briefs') : text('本期选读', 'In this issue') }}</h2>
        <ol>
          <li v-for="(item, index) in issue.items.slice(1, detail ? undefined : 6)" :key="index">
            <span class="accent number">{{ String(index + 2).padStart(2, '0') }}</span>
            <div lang="zh-CN">
              <a :href="item.sources[0].url" target="_blank" rel="noopener noreferrer">{{
                item.title
              }}</a>
              <template v-if="detail">
                <p>{{ item.sentence }}</p>
                <div class="row caption">
                  <a
                    v-for="s in item.sources"
                    :key="s.url"
                    :href="s.url"
                    target="_blank"
                    rel="noopener noreferrer"
                    >{{ s.name }} ↗</a
                  >
                </div>
              </template>
            </div>
            <small class="caption" lang="zh-CN">{{ item.section }}</small>
          </li>
        </ol>
      </section>
      <footer class="row spread">
        <span class="caption"
          >{{ text('发布时间', 'Published') }} · {{ date(issue.published_at, true) }}
          {{ text('北京时间', 'UTC+8') }}</span
        >
        <a
          v-if="!embedded"
          class="accent"
          href="#live/subscribe"
          @click="follow($event, '/subscribe')"
          >{{ text('查看订阅方案 →', 'View plans →') }}</a
        >
      </footer>
    </article>
  </main>
</template>

<style scoped>
header {
  margin-bottom: 28px;
}
.read,
.intro {
  display: grid;
  gap: 28px;
}
.feature {
  display: grid;
  grid-template-columns: 28% minmax(0, 1fr);
  gap: clamp(36px, 5vw, 72px);
  align-items: center;
}
.intro {
  gap: 22px;
}
.intro > .accent,
.entry .accent {
  font-size: var(--text-meta);
}
.issue-actions {
  border-block: 1px solid var(--rule);
  padding-block: 18px;
}
.stories h2 {
  font: 700 var(--text-title) / 1.5 var(--serif);
  margin-bottom: 20px;
}
.stories ol {
  display: grid;
  gap: 22px;
}
.stories li {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) auto;
  gap: 20px;
  align-items: baseline;
  font-size: 18px;
}
.stories small {
  text-align: right;
  max-width: 8em;
}
.number {
  font:
    400 17px/24px 'Source Serif 4',
    serif;
}
.stories p {
  margin-block: 8px;
  color: var(--muted);
  font-size: var(--text-body);
}
[data-page='issue'] li a:first-child:not(.row a) {
  font: 700 20px/1.6 var(--serif);
}
footer {
  border-top: 1px solid var(--rule);
  padding-top: 18px;
}
.filters {
  color: var(--muted);
}
.filters a {
  padding-block: 8px;
}
.filters [aria-current] {
  color: var(--accent);
  box-shadow: inset 0 -2px var(--accent);
}
.entry {
  display: grid;
  grid-template-columns: 80px minmax(0, 1fr);
  align-items: center;
  gap: 26px;
  padding-block: 24px;
  border-top: 1px solid var(--rule);
}
.entry h2 {
  margin: 6px 0;
  font: 700 22px/1.5 var(--serif);
}
.entry:hover {
  text-decoration: none;
}
.entry:hover h2 {
  color: var(--accent);
}
@media (max-width: 900px) {
  header {
    margin-bottom: 22px;
  }
  .feature,
  .read {
    gap: 20px;
  }
  .intro {
    gap: 12px;
  }
  .stories li {
    grid-template-columns: 24px minmax(0, 1fr) auto;
    gap: 10px;
    font-size: 16px;
  }
  .stories small {
    max-width: 5em;
    font-size: 13px;
  }
  .entry {
    grid-template-columns: 20% 1fr;
    gap: 18px;
  }
  .entry h2 {
    font-size: 18px;
  }
}
@media (max-width: 600px) {
  .feature {
    grid-template-columns: minmax(0, 1fr) 26%;
    gap: 12px 18px;
  }
  .intro {
    display: contents;
  }
  .cover {
    grid-area: 1/2/3/3;
  }
  .intro .accent {
    align-self: end;
    font-size: 12px;
  }
  .intro h1 {
    align-self: start;
  }
  .intro .summary,
  .sources {
    grid-column: 1 / -1;
  }
  .issue-actions nav {
    width: 100%;
    justify-content: space-between;
    font-size: 14px;
  }
  .issue-actions nav.row {
    gap: 8px;
  }
  [data-page='issue'] .stories li {
    grid-template-columns: 24px 1fr;
  }
  [data-page='issue'] .stories small {
    grid-column: 2;
    grid-row: 1;
    max-width: none;
    text-align: left;
  }
  [data-page='issue'] .stories li > div {
    grid-column: 2;
  }
}
</style>
