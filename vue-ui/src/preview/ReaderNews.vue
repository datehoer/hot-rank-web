<script setup lang="ts">
import { computed, ref, shallowRef, nextTick } from 'vue'
import { loadNews } from './feed'
import { useReaderText } from './readerText'
import type { TodayNewsItem } from '@/api/hotRank'
type Story = TodayNewsItem & { hot_source?: string }
defineEmits<{ close: [] }>()
const { en, text } = useReaderText()
const items = shallowRef<Story[]>([])
const busy = ref(false)
const error = ref<'pending' | 'failed' | 'empty'>()
const expanded = ref<number[]>([])
const today = computed(() => {
  const date = new Date()
  return (
    new Intl.DateTimeFormat(en.value ? 'en-US' : 'zh-CN', {
      month: 'short',
      day: 'numeric',
    }).format(date) +
    '  ·  ' +
    new Intl.DateTimeFormat(en.value ? 'en-US' : 'zh-CN', { weekday: 'long' }).format(date)
  )
})
let generation = 0
async function refresh() {
  const request = ++generation
  error.value = undefined
  expanded.value = []
  busy.value = true
  try {
    const data = await loadNews()
    if (request !== generation) return
    items.value = data ?? []
    if (!data?.length) error.value = data ? 'empty' : 'pending'
  } catch {
    if (request === generation) error.value = 'failed'
  } finally {
    if (request === generation) busy.value = false
  }
}
void refresh()
async function toggle(i: number, event: MouseEvent) {
  const article = (event.currentTarget as HTMLElement).closest('article')
  if (expanded.value.includes(i)) {
    expanded.value = expanded.value.filter((n) => n !== i)
    await nextTick()
    if (
      article &&
      article.getBoundingClientRect().top <
        (document.querySelector('.edition-top')?.clientHeight ?? 0)
    )
      article.scrollIntoView({
        block: 'start',
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      })
  } else expanded.value.push(i)
}
function source(item: Story) {
  if (item.hot_source) return item.hot_source
  return item.hot_url ? new URL(item.hot_url).hostname.replace(/^www\./, '') : ''
}
</script>
<template>
  <section class="reader-news">
    <header>
      <button @click="$emit('close')" :aria-label="text('返回', 'Back')">
        <img src="./art/ReaderArrowLeft.svg" alt="" />
      </button>
      <h2>{{ text('今日要闻', 'Top stories') }}</h2>
      <time
        >{{ today.split('  ·  ')[0]
        }}<span class="desktop-only"> · {{ today.split('  ·  ')[1] }}</span></time
      >
    </header>
    <div v-if="busy" class="tool-loading" role="status">
      {{ text('正在读取今日要闻…', 'Loading top stories…') }}
    </div>
    <div v-else-if="error" class="notice" role="status">
      {{
        error === 'pending'
          ? text('今日要闻正在生成，请稍后再试。', 'Today’s stories are being prepared.')
          : error === 'empty'
            ? text('暂时没有要闻。', 'No stories yet.')
            : text('今日要闻加载失败。', 'Unable to load stories.')
      }}
      <button @click="refresh">{{ text('重新加载', 'Retry') }}</button>
    </div>
    <template v-else>
      <article v-for="(item, i) in items" :key="i">
        <div class="news-title">
          <small v-if="item.hot_tag">{{ item.hot_tag }}</small>
          <h3>
            <a v-if="item.hot_url" :href="item.hot_url" rel="noopener noreferrer" target="_blank"
              >{{ item.hot_label }} <img src="./art/ReaderArrowTopRightOnSquare1.svg" alt=""
            /></a>
            <button
              v-else-if="item.content"
              @click="toggle(i, $event)"
              :aria-expanded="expanded.includes(i)"
            >
              {{ item.hot_label }}</button
            ><template v-else>{{ item.hot_label }}</template>
          </h3>
        </div>
        <p v-if="item.hot_content">{{ item.hot_content }}</p>
        <Transition name="expand">
          <div v-if="expanded.includes(i)" class="news-fold">
            <div class="news-copy" v-html="item.content"></div>
          </div>
        </Transition>
        <footer>
          <button
            v-if="item.content"
            @click="toggle(i, $event)"
            :aria-expanded="expanded.includes(i)"
          >
            <template v-if="expanded.includes(i)"
              >{{ text('收起全文', 'Collapse') }} <img src="./art/ReaderChevronUp.svg" alt=""
            /></template>
            <template v-else
              >{{ text('展开全文', 'Read more') }} <img src="./art/ReaderChevronDown.svg" alt=""
            /></template>
          </button>
          <a v-if="item.hot_url" :href="item.hot_url" target="_blank" rel="noopener noreferrer"
            >{{ source(item) }}<img src="./art/ReaderArrowTopRightOnSquare.svg" alt=""
          /></a>
        </footer></article
    ></template>
  </section>
</template>
<style scoped>
.reader-news {
  max-width: 880px;
  margin: 32px auto 80px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
header,
.news-title,
footer,
footer button,
footer a {
  display: flex;
  align-items: center;
  gap: 12px;
}
header {
  height: 54px;
  margin-bottom: 26px;
}
header button {
  padding: 12px;
  margin-left: -12px;
}
h2,
h3 {
  color: var(--ink);
  font: 700 var(--text-title) / 1.5 var(--serif);
}
time {
  margin-left: auto;
  font: var(--text-meta) / 22px var(--sans);
  white-space: pre;
}
article {
  scroll-margin-top: calc(var(--header-height) + 16px);
}
article + article {
  margin-top: 20px;
  padding-top: 28px;
  border-top: 1px solid var(--rule);
}
small {
  color: var(--accent);
  flex: none;
  max-width: 28%;
  font-size: var(--text-meta);
}
h3 {
  font-size: 23px;
  line-height: 34px;
}
h3 img {
  display: inline-block;
  margin-left: 4px;
}
h3 button {
  text-align: left;
}
a:hover,
button:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}
p,
.news-copy {
  margin-top: 12px;
}
.news-fold {
  display: grid;
  grid-template-rows: 1fr;
}
@media (prefers-reduced-motion: no-preference) {
  .expand-enter-active,
  .expand-leave-active {
    transition:
      grid-template-rows 180ms ease-out,
      opacity 150ms ease-out;
  }
  .expand-enter-from,
  .expand-leave-to {
    grid-template-rows: 0fr;
    opacity: 0;
  }
}
.news-copy {
  min-height: 0;
  overflow: hidden;
  color: var(--ink);
  white-space: pre-line;
}
.news-copy :deep(a) {
  text-decoration: underline;
  color: var(--accent);
}
.news-copy :deep(pre) {
  overflow: auto;
}
footer {
  margin-top: 4px;
  font-size: var(--text-meta);
  line-height: 22px;
}
footer button {
  color: var(--accent);
  gap: 6px;
  min-height: 44px;
}
footer :is(a, span) {
  margin-left: auto;
  gap: 8px;
  text-align: right;
  max-width: 60%;
  padding-block: 11px;
}
.dark img {
  filter: brightness(1.65);
}
@media (max-width: 760px) {
  .reader-news {
    margin-top: 20px;
  }
  header {
    height: 44px;
    margin-bottom: 18px;
  }
  h3 {
    font-size: 20px;
    line-height: 30px;
  }
  p,
  .news-copy {
    margin-top: 8px;
  }
  article + article {
    margin-top: 10px;
    padding-top: 20px;
  }
  footer {
    margin-top: 0;
  }
}
</style>
