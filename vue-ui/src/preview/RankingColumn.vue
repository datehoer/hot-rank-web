<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import type { HotSection } from '@/api/hotRank'
import { useReaderText } from './readerText'

const { text, countText, updatedText } = useReaderText()
const props = defineProps<{
  board: HotSection
  wrap: boolean
  scope: string
  memory: Map<string, { top: number; limit: number }>
}>()
const emit = defineEmits<{ open: [] }>()
const scroller = ref<HTMLOListElement>()
const batch = 16
// A new keyed column is mounted on category changes. Render the
// saved batch before restoring its offset, even when the grid initially hides.
const memoryKey = props.scope + '/' + props.board.name
const saved = props.memory.get(memoryKey)
const limit = ref(saved?.limit ?? batch)
let restoreTop = saved?.top ?? 0
const total = computed(() => props.board.data.length)
const canLoad = computed(() => limit.value < props.board.data.length)
const entries = computed(() => props.board.data.slice(0, limit.value))
const scrollable = ref(props.board.data.length > 10)
const scrolled = ref(false)

function onScroll() {
  const el = scroller.value
  if (!el || !el.clientHeight) return
  const height = el.clientHeight
  const distance = el.scrollHeight - height
  if (restoreTop > 0) {
    el.scrollTop = restoreTop
    restoreTop = 0
  }
  // WebKit reports positions outside the list during a rubber-band gesture.
  const top = Math.max(0, Math.min(distance, el.scrollTop))
  const remaining = distance - top
  scrollable.value = distance > 1 || canLoad.value
  scrolled.value = top > 1

  // Append before the last visible row so wheel and touch momentum can continue.
  if (canLoad.value && remaining <= height / 2) limit.value += batch
  if (top > 0) props.memory.set(memoryKey, { top, limit: limit.value })
  else props.memory.delete(memoryKey)
}

let observer: ResizeObserver | undefined
onMounted(() => {
  if (!scroller.value) return
  if (restoreTop) onScroll()
  observer = new ResizeObserver(onScroll)
  observer.observe(scroller.value)
})
onBeforeUnmount(() => observer?.disconnect())
watch([entries, () => props.wrap], onScroll, { flush: 'post' })

function backToTop() {
  scroller.value?.scrollTo({
    top: 0,
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
  })
}
</script>
<template>
  <section class="rank-column">
    <header>
      <h2>
        <button
          @click="emit('open')"
          :aria-label="board.name + text('，查看完整榜单', ', view full list')"
        >
          <span>{{ board.name }}</span>
          <picture
            ><source media="(max-width: 760px)" srcset="./art/ArrowRightMobile.svg" />
            <img src="./art/ArrowRight.svg" alt=""
          /></picture>
        </button>
      </h2>
      <span>{{ countText(total) }}</span>
    </header>
    <ol
      ref="scroller"
      :aria-label="board.name"
      :tabindex="!scrollable ? undefined : 0"
      :class="{ multiline: wrap }"
      @scroll.passive="onScroll"
    >
      <li v-for="(item, i) in entries" :key="i">
        <span class="number">{{ String(i + 1).padStart(2, '0') }}</span>
        <a
          v-if="item.hot_url"
          :href="item.hot_url"
          :title="item.hot_label"
          target="_blank"
          rel="noopener noreferrer"
          >{{ item.hot_label }}</a
        >
        <span v-else :title="item.hot_label">{{ item.hot_label }}</span>
      </li>
    </ol>
    <footer>
      <span v-if="board.insert_time">{{ updatedText(board.insert_time.slice(11, 16)) }}</span>
      <button v-if="scrolled" class="all-link" @click="backToTop">
        {{ text('回到榜首', 'Back to top') }}
      </button>
      <button v-else-if="scrollable" class="all-link" @click="emit('open')">
        {{ text('查看全部', 'View all') }}
      </button>
    </footer>
  </section>
</template>
<style scoped>
.rank-column {
  min-width: 0;
  --row: 39px;
  --list: 390px;
  --num: 42px;
  --head: 60px;
}
header,
footer,
h2 button,
footer button {
  display: flex;
  align-items: center;
}
header,
footer {
  justify-content: space-between;
  color: var(--grey);
}
header {
  height: var(--head);
  font-size: var(--text-meta);
  line-height: 22px;
  gap: 8px;
  white-space: nowrap;
}
h2 {
  min-width: 0;
  font: 700 var(--text-title) / 1.5 var(--serif);
  color: var(--ink);
}
h2 button {
  max-width: 100%;
  gap: 12px;
  height: 48px;
  text-align: left;
}
h2 button span,
.rank-column ol:not(.multiline) li > :last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
picture {
  flex-shrink: 0;
}
ol {
  height: var(--list);
  overflow-y: auto;
  scrollbar-width: none;
  outline-offset: 2px;
}
ol::-webkit-scrollbar {
  display: none;
}
li {
  display: grid;
  grid-template-columns: var(--num) minmax(0, 1fr);
  align-items: center;
  font-size: var(--text-body);
  line-height: 26px;
}
li > .number {
  color: var(--grey);
  font:
    400 var(--text-body) / var(--row) 'Source Serif 4',
    serif;
  align-self: start;
}
li:first-child > .number,
button:hover,
a:hover {
  color: var(--accent);
}
li > :last-child {
  line-height: 26px;
  text-align: left;
  padding-block: calc((var(--row) - 26px) / 2);
  overflow-wrap: anywhere;
}
li > :last-child:focus-visible,
ol:focus-visible {
  outline-offset: -2px;
}
footer {
  height: 43px;
  border-bottom: 1px solid var(--rule);
  font-size: var(--text-meta);
  line-height: 20px;
}
footer button {
  margin-left: auto;
  height: 100%;
  color: var(--muted);
}
@media (max-width: 760px) {
  .rank-column {
    --row: 44px;
    --list: 352px;
    --head: 52px;
    --num: 38px;
  }
  h2 button {
    height: 38px;
  }
}
</style>
