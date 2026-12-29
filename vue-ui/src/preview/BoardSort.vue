<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronUpIcon, ChevronDownIcon, EyeIcon, EyeSlashIcon } from '@heroicons/vue/24/outline'
import ToolSheet from './ToolSheet.vue'
import { useReaderText } from './readerText'

const props = defineProps<{
  names: string[]
  order: string[]
  hidden: string[]
  loading: boolean
  counts?: Record<string, number>
}>()
const emit = defineEmits<{ save: [order: string[], hidden: string[]]; close: [] }>()
const { en, text, countText } = useReaderText()
const list = ref<HTMLOListElement>()
const announcement = ref('')
const ordered = ref<string[]>([])
const excluded = ref(new Set<string>())
const available = computed(() => new Set(props.names))
const rows = computed(() => ordered.value.filter((name) => available.value.has(name)))
let edited = false

// A quick first paint can contain fewer boards than the eventual full feed.
// Preserve saved positions and edits even when a board isn't currently loaded.
watch(
  () => [props.names, props.order, props.hidden],
  () => {
    ordered.value = [...new Set([...(edited ? ordered.value : props.order), ...props.names])]
    if (!edited) excluded.value = new Set(props.hidden)
  },
  { deep: true, immediate: true },
)

function reset() {
  edited = true
  ordered.value = [...available.value]
  excluded.value.clear()
  announcement.value = en.value ? 'Default order restored' : '已重置排序和隐藏设置'
  if (list.value) list.value.scrollTop = 0
}

function toggle(name: string) {
  edited = true
  if (excluded.value.has(name)) {
    excluded.value.delete(name)
    announcement.value = en.value ? name + ' shown' : '已显示' + name
  } else {
    excluded.value.add(name)
    announcement.value = en.value ? name + ' hidden' : '已隐藏' + name
  }
}

function move(name: string, index: number, button?: EventTarget | null) {
  const target = rows.value[index]
  if (!target || target === name || !available.value.has(name)) return
  edited = true
  const next = [...rows.value]
  next.splice(next.indexOf(name), 1)
  next.splice(index, 0, name)
  let i = 0
  ordered.value = ordered.value.map((n) => (available.value.has(n) ? next[i++] : n))
  announcement.value = en.value
    ? name + ' moved to position ' + (index + 1)
    : name + '已移至第 ' + (index + 1) + ' 位'
  if (button instanceof HTMLButtonElement)
    void nextTick(() => {
      button.focus({ preventScroll: true })
      button.closest('li')?.scrollIntoView({ block: 'nearest' })
    })
}

// The scroll container holds capture so moving a row never loses the pointer.
const dragged = ref('')
const target = ref('')
const movingUp = computed(
  () => rows.value.indexOf(target.value) < rows.value.indexOf(dragged.value),
)
let pointer = -1
let y = 0
let frame = 0
function updateTarget() {
  const el = list.value
  if (!el || !dragged.value) return
  const rect = el.getBoundingClientRect()
  const delta = y < rect.top + 24 ? -7 : y > rect.bottom - 24 ? 7 : 0
  if (delta) el.scrollTop += delta
  const row = document
    .elementFromPoint(rect.left + 12, Math.min(rect.bottom - 2, Math.max(rect.top + 2, y)))
    ?.closest('li')
  if (row && el.contains(row)) target.value = row.dataset.name ?? ''
  if (delta) frame = requestAnimationFrame(updateTarget)
}
function begin(event: PointerEvent, name: string) {
  if (!list.value || !event.isPrimary || event.button !== 0 || dragged.value) return
  pointer = event.pointerId
  list.value.setPointerCapture(pointer)
  dragged.value = target.value = name
}
function drag(event: PointerEvent) {
  if (event.pointerId !== pointer) return
  y = event.clientY
  cancelAnimationFrame(frame)
  updateTarget()
}
function release(event?: PointerEvent) {
  if (event && event.pointerId !== pointer) return
  cancelAnimationFrame(frame)
  if (event?.type === 'pointerup') move(dragged.value, rows.value.indexOf(target.value))
  pointer = -1
  dragged.value = target.value = ''
}
onBeforeUnmount(() => release())
</script>
<template>
  <ToolSheet
    class="board-sort"
    :title="text('板块排序', 'Board order')"
    :description="
      text(
        '拖动或点箭头排序，点眼睛隐藏榜单。',
        'Drag or use the arrows to reorder. Tap the eye to hide a board.',
      )
    "
    @close="emit('close')"
  >
    <span class="sr-only" role="status">{{ announcement }}</span>
    <ol
      v-if="rows.length"
      ref="list"
      :aria-busy="loading"
      @pointermove="drag"
      @pointerup="release"
      @pointercancel="release"
      @lostpointercapture="release"
    >
      <li
        v-for="(name, index) in rows"
        :key="name"
        :data-name="name"
        :class="{
          concealed: excluded.has(name),
          dragging: dragged === name,
          destination: target === name && dragged !== name,
          before: target === name && movingUp,
        }"
      >
        <span class="handle" aria-hidden="true" @pointerdown="begin($event, name)">
          <svg viewBox="0 0 16 24" fill="currentColor">
            <g v-for="y in [5, 12, 19]" :key="y">
              <circle cx="5" :cy="y" r="1.5" />
              <circle cx="11" :cy="y" r="1.5" />
            </g>
          </svg>
        </span>
        <span class="name">{{ name }}</span>
        <small v-if="counts?.[name] != null">{{ countText(counts[name]) }}</small>
        <button
          v-for="step in [-1, 1]"
          :key="step"
          type="button"
          :aria-label="(step < 0 ? text('上移', 'Move up ') : text('下移', 'Move down ')) + name"
          :aria-disabled="!rows[index + step]"
          @click="move(name, index + step, $event.currentTarget)"
        >
          <ChevronUpIcon v-if="step < 0" aria-hidden="true" />
          <ChevronDownIcon v-else aria-hidden="true" />
        </button>
        <button
          type="button"
          :aria-label="(excluded.has(name) ? text('显示', 'Show ') : text('隐藏', 'Hide ')) + name"
          :title="
            excluded.has(name) ? text('显示榜单', 'Show board') : text('隐藏榜单', 'Hide board')
          "
          @click="toggle(name)"
        >
          <EyeSlashIcon v-if="excluded.has(name)" aria-hidden="true" />
          <EyeIcon v-else aria-hidden="true" />
        </button>
      </li>
    </ol>
    <p v-else role="status">
      {{
        loading
          ? text('正在读取榜单…', 'Loading…')
          : text('暂无可排序的榜单', 'No boards available')
      }}
    </p>
    <footer>
      <button type="button" :disabled="!rows.length" @click="reset">
        {{ text('恢复默认', 'Reset') }}
      </button>
      <button type="button" :disabled="!rows.length" @click="emit('save', ordered, [...excluded])">
        {{ text('保存', 'Save') }}
      </button>
    </footer>
  </ToolSheet>
</template>
<style scoped>
ol {
  --row: 56px;
  border-block: 1px solid var(--rule);
  max-height: calc(8 * var(--row) + 1px);
  min-height: var(--row);
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--rule) transparent;
}
li,
footer {
  display: flex;
  align-items: center;
}
li {
  min-height: var(--row);
  padding-block: 4px;
}
li:not(:last-child) {
  box-shadow: inset 0 -1px var(--rule);
}
.handle,
li button {
  display: grid;
  place-items: center;
  height: 44px;
  flex: none;
  color: var(--muted);
}
.handle {
  width: 34px;
  padding-right: 10px;
  cursor: grab;
  user-select: none;
  touch-action: none;
}
.handle svg {
  width: 16px;
}
.name {
  flex: 1;
  overflow-wrap: anywhere;
  padding-right: 8px;
  line-height: 22px;
}
small {
  color: var(--muted);
  margin-right: 16px;
  font-size: var(--text-meta);
  font-variant-numeric: tabular-nums;
}
li button {
  width: 40px;
  outline-offset: -3px;
  border-radius: 6px;
}
li button svg {
  width: 18px;
  stroke-width: 1.8;
}
li button:last-child {
  margin-left: 8px;
}
li button:last-child svg {
  width: 20px;
}
li button:hover:not([aria-disabled='true']),
.handle:hover {
  color: var(--accent);
}
li button:hover:not([aria-disabled='true']) {
  background: var(--wash);
}
button:disabled,
button[aria-disabled='true'] {
  cursor: default;
  opacity: 0.3;
}
.concealed .name,
.concealed small {
  color: var(--grey);
}
.concealed .name {
  text-decoration: line-through;
}
.concealed button:last-child {
  color: var(--accent);
}
.dragging {
  opacity: 0.5;
}
li.destination {
  background: var(--wash);
  box-shadow: inset 0 -2px var(--accent);
}
li.destination.before {
  box-shadow: inset 0 2px var(--accent);
}
footer {
  flex: none;
  justify-content: space-between;
  margin-top: 18px;
}
footer button {
  min-height: 44px;
  color: var(--muted);
}
footer button:last-child {
  padding-inline: 24px;
  background: var(--ink);
  color: var(--paper);
  border-radius: 6px;
}
footer button:hover:not(:disabled) {
  text-decoration: underline;
  text-underline-offset: 4px;
}
@media (max-width: 500px) {
  .handle {
    width: 30px;
    padding-right: 8px;
  }
  small {
    display: none;
  }
  li button {
    width: 38px;
  }
  li button:last-child {
    margin-left: 0;
  }
}
</style>
