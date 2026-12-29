<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import {
  BookOpenIcon,
  StarIcon,
  ChatBubbleLeftRightIcon,
  SparklesIcon,
} from '@heroicons/vue/24/outline'

import { feedbackUrl, useReaderText } from './readerText'
const { text, updatedText } = useReaderText()
defineProps<{
  updated: string
  busy: boolean
  canRestore: boolean
  following: string[]
}>()
type Action =
  | 'sort'
  | 'display'
  | 'calendar'
  | 'music'
  | 'rss'
  | 'language'
  | 'news'
  | 'refresh'
  | 'follow'
  | 'restore'
  | 'assistant'
  | 'read'
const emit = defineEmits<(event: Action) => void>()
function act(event: Action) {
  close(true)
  emit(event)
}
const dark = defineModel<boolean>('dark', { required: true })

const expanded = defineModel<boolean>('expanded', { required: true })
const box = ref<HTMLDivElement>()
const position = ref({})
let anchor: HTMLButtonElement | null = null

function place() {
  if (!anchor?.isConnected) return close()
  const rect = anchor.getBoundingClientRect()
  if (rect.bottom < 0 || rect.top > window.innerHeight) return close()
  const top = Math.round(rect.bottom + 6)
  const right = Math.min(window.innerWidth - 12, rect.right)
  const width = Math.min(window.innerWidth > 760 ? 318 : 366, right - 12)
  const left = right - width
  position.value = {
    top: top + 'px',
    left: left + 'px',
    width: width + 'px',
    maxHeight: 'calc(100dvh - ' + (top + 12) + 'px)',
  }
}
function close(restore = false) {
  expanded.value = false
  if (restore) anchor?.focus({ preventScroll: true })
}
function outside(event: Event) {
  const el = event.target as Node
  if (!box.value?.contains(el) && !anchor?.contains(el)) close()
}
function toggleTheme() {
  dark.value = !dark.value
  close(true)
}
function key(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    close(true)
    return
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const items = Array.from(
    box.value?.querySelectorAll<HTMLElement>('button:enabled, a[href]') ?? [],
  ).filter((item) => item.getClientRects().length)
  if (!items.length) return
  if (event.key === 'Home' || event.key === 'End') {
    items[event.key === 'Home' ? 0 : items.length - 1].focus()
    return
  }
  const current = items.indexOf(document.activeElement as HTMLElement)
  const delta = event.key === 'ArrowDown' ? 1 : -1
  items[
    current < 0
      ? delta === 1
        ? 0
        : items.length - 1
      : (current + delta + items.length) % items.length
  ]?.focus()
}
function toggle(event: MouseEvent) {
  if (expanded.value) return close(true)
  anchor = event.currentTarget as HTMLButtonElement
  open(event.detail === 0 ? '.tools-main > button:enabled' : '')
}
function open(focusSelector: string) {
  if (!anchor?.isConnected) return
  place()
  expanded.value = true
  if (focusSelector)
    void nextTick(() =>
      Array.from(box.value?.querySelectorAll<HTMLElement>(focusSelector) ?? [])
        .find((element) => element.getClientRects().length)
        ?.focus({ preventScroll: true }),
    )
}
function reopen() {
  open('.display')
}
function unbind() {
  document.removeEventListener('pointerdown', outside, true)
  document.removeEventListener('focusin', outside)
  document.removeEventListener('keydown', key)
  window.removeEventListener('resize', place)
  window.removeEventListener('scroll', place)
}
watch(expanded, (open) => {
  if (!open) return unbind()
  document.addEventListener('pointerdown', outside, true)
  document.addEventListener('focusin', outside)
  document.addEventListener('keydown', key)
  window.addEventListener('resize', place)
  window.addEventListener('scroll', place, { passive: true })
})
// Warm the small local menu icons only after the first render.
onMounted(() => {
  const icons = import.meta.glob<string>('./tools/[A-Z]*.svg', {
    eager: true,
    query: '?url',
    import: 'default',
  })
  for (const src of Object.values(icons)) {
    const image = new Image()
    image.fetchPriority = 'low'
    image.src = src
  }
})
onBeforeUnmount(unbind)
defineExpose({ toggle, reopen })
</script>
<template>
  <Transition name="unfold">
    <div
      v-if="expanded"
      id="reader-tools"
      ref="box"
      class="tools"
      role="region"
      :aria-label="text('更多工具', 'More tools')"
      :style="position"
    >
      <div class="tools-main">
        <header class="mobile-heading">
          <h2>{{ text('更多工具', 'More tools') }}</h2>
          <button type="button" :aria-label="text('关闭', 'Close')" @click="close(true)">
            <img src="./tools/MobileClose.svg" width="22" height="22" alt="" />
          </button>
        </header>
        <button class="mobile-only" @click="act('news')">
          <img width="20" height="20" src="./tools/Newspaper.svg" alt="" />{{
            text('今日要闻', 'Top stories')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button class="mobile-only" @click="act('read')">
          <BookOpenIcon />{{ text('全球早晚刊', 'Daily editions')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button :disabled="busy" @click="act('refresh')">
          <img
            width="20"
            height="20"
            src="./tools/ArrowPath.svg"
            :class="{ spinning: busy }"
            alt=""
          />{{ text('刷新榜单', 'Refresh boards')
          }}<small>{{
            busy ? text('更新中…', 'Updating…') : updated ? updatedText(updated) : ''
          }}</small>
        </button>
        <button class="mobile-ai" @click="act('assistant')">
          <SparklesIcon />{{ text('问 AI', 'Ask AI')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <hr />
        <button class="display" @click="act('display')">
          <img width="20" height="20" src="./tools/AdjustmentsHorizontal.svg" alt="" />{{
            text('显示设置', 'Display settings')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button @click="act('sort')">
          <img width="20" height="20" src="./tools/QueueList.svg" alt="" />{{
            text('板块排序', 'Board order')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button @click="act('follow')">
          <StarIcon />{{ text('管理关注', 'Manage following') }}
          <small v-if="following.length">{{ following.length }}</small>
          <img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button v-if="canRestore" @click="act('restore')">
          <BookOpenIcon />{{ text('显示往期选读', 'Show archive banner') }}
        </button>
        <button role="switch" :aria-checked="dark" @click="toggleTheme">
          <img width="20" height="20" src="./tools/Moon.svg" alt="" />{{
            text('深色模式', 'Dark mode')
          }}<span class="switch" />
        </button>
        <hr />
        <button @click="act('calendar')">
          <img width="20" height="20" src="./tools/CalendarDays.svg" alt="" />{{
            text('日历与黄历', 'Calendar & almanac')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button @click="act('music')">
          <img width="20" height="20" src="./tools/MusicalNote.svg" alt="" />{{
            text('音乐播放器', 'Music player')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <button @click="act('rss')">
          <img width="20" height="20" src="./tools/Rss.svg" alt="" />{{
            text('RSS 订阅', 'RSS feeds')
          }}<img class="end-icon" width="18" height="18" src="./tools/ChevronRight.svg" alt="" />
        </button>
        <hr />
        <button @click="act('language')">
          <img width="20" height="20" src="./tools/Language.svg" alt="" />{{
            text('切换到英文', 'Switch to Chinese')
          }}<small>{{ text('English', '中文') }}</small>
        </button>
        <a
          class="mobile-only"
          :href="feedbackUrl"
          target="_blank"
          rel="noopener noreferrer"
          @click="close()"
        >
          <ChatBubbleLeftRightIcon />{{ text('意见反馈', 'Feedback') }}
          <img
            class="end-icon"
            width="18"
            height="18"
            src="./tools/ArrowTopRightOnSquare.svg"
            alt=""
          />
        </a>
        <a
          href="https://github.com/datehoer/hot-rank-web"
          target="_blank"
          rel="noopener noreferrer"
          @click="close()"
          ><img width="20" height="20" src="./tools/Link.svg" alt="" />GitHub<img
            class="end-icon"
            width="18"
            height="18"
            src="./tools/ArrowTopRightOnSquare.svg"
            alt=""
        /></a>
      </div>
    </div>
  </Transition>
</template>
<style scoped>
.tools {
  position: fixed;
  z-index: 60;
  overflow: auto;
  overscroll-behavior: contain;
  background: #fffefc;
  border: 1px solid var(--rule);
  border-radius: 12px;
  padding: 16px 22px;
  color: var(--ink);
  box-shadow: 0 0 0 100vmax rgb(25 24 21 / 12%);
  font: 400 var(--text-body) / 26px var(--sans);
  transform-origin: top right;
}
:global(.dark .tools) {
  background: #252420;
}
:global(.dark .tools img) {
  filter: brightness(1.9);
}
.tools :is(button, a) {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 52px;
  width: 100%;
  text-align: left;
  position: relative;
}
.tools :is(button, a):hover:not(:disabled) {
  color: var(--accent);
}
.tools :is(button, a):hover:not(:disabled)::before {
  content: '';
  background: currentColor;
  opacity: 0.05;
  position: absolute;
  inset: 3px -10px;
  border-radius: 5px;
}
hr {
  border-color: var(--rule);
}
.tools small,
.end-icon,
.switch {
  margin-left: auto;
}
.tools small + .end-icon {
  margin-left: 0;
}
.tools small {
  color: var(--muted);
  font-size: var(--text-meta);
}
svg {
  width: 20px;
  color: var(--muted);
}
.switch {
  width: 44px;
  height: 26px;
  padding: 3px;
  background: #78746d;
  border-radius: 20px;
  transition: background 0.16s;
}
.switch:after {
  content: '';
  display: block;
  background: white;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  transition: transform 0.18s ease;
}
[aria-checked='true'] .switch {
  background: var(--accent);
}
[aria-checked='true'] .switch:after {
  transform: translateX(18px);
}
.unfold-enter-active,
.unfold-leave-active {
  transition:
    opacity 0.15s,
    transform 0.18s cubic-bezier(0.2, 0.8, 0.2, 1);
}
.unfold-enter-from,
.unfold-leave-to {
  opacity: 0;
  transform: translateY(-7px) scale(0.97);
}
.unfold-leave-active {
  pointer-events: none;
  transition-duration: 0.1s;
}
.tools-main {
  animation: reveal 0.16s ease-out;
}
@keyframes reveal {
  from {
    opacity: 0.4;
    transform: translateX(4px);
  }
}
@media (min-width: 761px) {
  .mobile-heading,
  .tools .mobile-ai,
  .tools .mobile-only {
    display: none;
  }
}
@media (min-width: 761px) and (max-width: 1110px) {
  .tools:lang(en) .mobile-only {
    display: flex;
  }
}
@media (max-width: 760px) {
  .tools {
    box-shadow: 0 0 0 100vmax rgb(25 24 21 / 25%);
  }
  .mobile-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 46px;
  }
  .mobile-heading h2 {
    font: 700 20px/30px var(--serif);
  }
  .tools .mobile-heading button {
    width: 44px;
    justify-content: center;
    margin-right: -11px;
  }
  .tools :is(button, a) {
    min-height: 48px;
  }
}
@media (max-height: 730px) {
  .tools {
    padding-block: 8px;
  }
  .tools :is(button, a) {
    min-height: 44px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .unfold-enter-from,
  .unfold-leave-to {
    transform: none;
  }
  .tools.unfold-enter-active,
  .tools.unfold-leave-active,
  .tools *,
  .switch:after {
    animation: none;
    transition: none;
  }
}
</style>
