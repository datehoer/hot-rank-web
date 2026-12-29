<script setup lang="ts">
import { computed, nextTick, onActivated, ref, watch } from 'vue'
import type { HotSection } from '@/api/hotRank'
import { safeExternalUrl } from '@/utils/safeAgentContent'
import back from './detail/back.svg'
import { useReaderText } from './readerText'

const { text, countText } = useReaderText()
const props = defineProps<{
  section: HotSection
  followed: boolean
  startIndex: number
}>()
const emit = defineEmits<{ close: []; follow: []; ask: [index: number] }>()
const list = ref<HTMLOListElement>()
const batch = 16
const count = ref(batch * 2)
let readingTop = 0
const total = computed(() => props.section.data.length)
const entries = computed(() =>
  props.section.data.slice(0, count.value).map((item) => ({
    text: item.hot_label,
    href: safeExternalUrl(item.hot_url),
  })),
)

// Replacing a board's data during a refresh must not re-focus or rewind it.
watch(
  [() => props.section.name, () => props.startIndex],
  async () => {
    readingTop = 0
    const start = Math.max(0, Math.min(props.section.data.length - 1, props.startIndex))
    count.value = Math.max(2, Math.ceil(start / batch) + 1) * batch
    await nextTick()
    const el = list.value
    if (!el?.isConnected) return
    const row = el.children[start] as HTMLElement | undefined
    el.scrollTop = row?.offsetTop ?? 0
    readingTop = el.scrollTop
    el.focus({ preventScroll: true })
  },
  { immediate: true },
)

onActivated(() => {
  if (list.value && readingTop > 0) list.value.scrollTop = readingTop
})

function onScroll() {
  const el = list.value
  if (!el?.isConnected || !el.clientHeight) return
  const distance = el.scrollHeight - el.clientHeight
  readingTop = Math.max(0, Math.min(distance, el.scrollTop))
  if (count.value < props.section.data.length && distance - readingTop <= el.clientHeight / 2)
    count.value += batch
}
</script>

<template>
  <section class="board-detail" @keydown.esc.stop="emit('close')">
    <header>
      <button
        type="button"
        class="back"
        :aria-label="text('返回首页', 'Back to home')"
        @click="emit('close')"
      >
        <img :src="back" alt="" />
      </button>
      <h2>{{ section.name }}</h2>
      <span>{{ countText(total) }}</span>
    </header>
    <ol
      ref="list"
      tabindex="0"
      :aria-label="section.name + text('完整榜单', ' full list')"
      @scroll.passive="onScroll"
    >
      <li
        v-for="(entry, i) in entries"
        :key="i"
        :class="{ chosen: i === startIndex && startIndex > 0 }"
        :aria-current="i === startIndex && startIndex > 0 ? true : undefined"
      >
        <span class="number">{{ String(i + 1).padStart(2, '0') }}</span>
        <a
          v-if="entry.href"
          class="story"
          :href="entry.href"
          target="_blank"
          rel="noopener noreferrer"
          >{{ entry.text }}</a
        >
        <span v-else class="story">{{ entry.text }}</span>
        <button
          type="button"
          :aria-label="text('问 AI', 'Ask AI') + ' · ' + entry.text"
          @click="emit('ask', i)"
        >
          {{ text('问 AI', 'Ask AI') }}
        </button>
      </li>
    </ol>
    <footer>
      <span aria-live="polite">{{
        text(
          '已加载 ' + entries.length + ' / ' + total + ' 条',
          entries.length + ' of ' + total + ' loaded',
        )
      }}</span>
      <button type="button" class="follow" :aria-pressed="followed" @click="emit('follow')">
        {{ followed ? text('已关注', 'Following') : text('关注', 'Follow') }}
      </button>
      <button type="button" @click="emit('close')">{{ text('返回首页', 'Home') }}</button>
    </footer>
  </section>
</template>

<style scoped>
.board-detail {
  --inset: 24px;
  --gap: 24px;
  width: min(100%, 828px);
  margin-inline: auto;
  padding-block: 26px;
  color: var(--ink);
  font: 400 var(--text-meta) / 22px var(--sans);
}
header,
footer,
li {
  display: flex;
  align-items: center;
  padding-inline: var(--inset);
}
header {
  gap: 12px;
  min-height: 54px;
  padding-bottom: var(--gap);
  border-bottom: 1px solid var(--rule);
  box-sizing: content-box;
  color: var(--muted);
}
.back {
  margin-inline: -11.5px;
  display: grid;
  width: 44px;
  flex: none;
  place-items: center;
}
.dark .board-detail .back img {
  filter: brightness(2);
}
h2 {
  color: var(--ink);
  flex: 1;
  font: 700 var(--text-title) / 1.5 var(--serif);
  overflow-wrap: anywhere;
}
header span,
button {
  white-space: nowrap;
}
button {
  min-height: 44px;
}
ol {
  position: relative;
  height: clamp(215px, calc(100dvh - 314px), 710px);
  margin-top: var(--gap);
  overflow-y: auto;
  scrollbar-width: thin;
  outline-offset: 2px;
}
li {
  min-height: 54px;
  gap: 8px;
}
.number {
  flex: 0 0 26px;
  color: var(--muted);
  font:
    400 var(--text-body) / 24px 'Source Serif 4',
    serif;
}
li:first-child .number,
li button,
footer button,
.story:hover:is(a) {
  color: var(--accent);
}
.story {
  font-size: var(--text-body);
  line-height: 26px;
  flex: 1;
  max-width: 682px;
  padding-block: 6px;
  overflow-wrap: anywhere;
}
li button {
  margin-left: auto;
  text-align: right;
  min-width: 44px;
}
footer {
  margin-top: calc(var(--gap) - 10px);
  justify-content: space-between;
  gap: 6px;
}
footer span,
.follow {
  color: var(--muted);
  line-height: 20px;
}
.follow[aria-pressed='true'] {
  color: var(--accent);
}
button:hover,
a:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}
@media (max-width: 760px) {
  .board-detail {
    --inset: 12px;
    --gap: 18px;
    padding-block: 24px;
  }
  header {
    min-height: 44px;
  }
  ol {
    height: clamp(190px, calc(100dvh - 286px), 558px);
  }
  li {
    min-height: 60px;
  }
  li button {
    min-width: 36px;
  }
}
.chosen {
  background: color-mix(in srgb, var(--ink) 5%, var(--paper));
  border-radius: 6px;
}
</style>
