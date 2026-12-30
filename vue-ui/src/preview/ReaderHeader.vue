<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { pilot } from './newsletter'
import { viewer } from './readerAccount'
import { categories } from './feed'
import { feedbackUrl, useReaderText } from './readerText'
const { en, text, updatedText } = useReaderText()
const props = defineProps<{
  tab: string
  updated: string
  menuOpen: boolean
  busy: boolean
  active: 'read' | 'news' | null
}>()
const emit = defineEmits<{
  home: []
  account: []
  news: []
  assistant: []
  menu: [event: MouseEvent]
  press: [page: 'read']
  category: [name: string]
}>()
const english = ['All', 'Following', 'News', 'Tech', 'Community', 'Culture', 'Finance']
const flow = ref<HTMLElement>()
const left = ref(false)
const right = ref(false)
function edges() {
  const nav = flow.value
  if (!nav) return
  left.value = nav.scrollLeft > 1
  right.value = nav.scrollWidth - nav.scrollLeft - nav.clientWidth > 1
}
function reveal() {
  const nav = flow.value
  const button = nav?.querySelector<HTMLElement>('[aria-current="page"],[aria-pressed="true"]')
  if (!nav || !button || !nav.clientWidth) return
  const rect = button.getBoundingClientRect(),
    box = nav.getBoundingClientRect()
  // Line up the utility links as a group, keeping partial words out of view.
  const actions = button.closest('nav.reader-actions')
  if (actions && actions.clientWidth <= nav.clientWidth + 1) nav.scrollLeft = nav.scrollWidth
  else if (rect.left < box.left + 12 || rect.right > box.right - 12) {
    nav.scrollLeft += rect.left - box.left - (box.width - rect.width) / 2
  }
  edges()
}
let observer: ResizeObserver | undefined
onMounted(() => {
  observer = new ResizeObserver(reveal)
  if (flow.value) {
    observer.observe(flow.value)
    for (const group of flow.value.children) observer.observe(group)
  }
})
onBeforeUnmount(() => observer?.disconnect())
watch([() => props.tab, () => props.active, en], reveal, { flush: 'post' })
</script>
<template>
  <div class="edition-top">
    <header class="brand-row">
      <h1>
        <button :aria-label="text('HotDay 首页', 'HotDay home')" @click="emit('home')">
          HotDay<span>.</span>
        </button>
      </h1>
      <div
        ref="flow"
        class="header-flow"
        :class="{ 'fade-left': left, 'fade-right': right }"
        @scroll.passive="edges"
      >
        <nav class="categories" :aria-label="text('分类', 'Categories')">
          <button
            v-for="(name, i) in categories"
            :key="name"
            :aria-pressed="!active && tab === name"
            @click="emit('category', name)"
          >
            {{ en ? english[i] : name }}
          </button>
        </nav>
        <nav class="reader-actions" :aria-label="text('主要操作', 'Main actions')">
          <span class="stamp" :title="text('最新平台更新时间', 'Most recent update')">
            <template v-if="busy"
              ><i class="busy-wheel" />{{ text('更新中', 'Updating') }}</template
            >
            <template v-else-if="updated">{{ updatedText(updated) }}</template>
          </span>
          <button
            class="news-link"
            :aria-current="active === 'news' ? 'page' : undefined"
            @click="emit('news')"
          >
            <span class="desktop-only">{{ text('今日', 'Top ') }}</span
            >{{ text('要闻', 'Stories') }}
          </button>
          <button
            class="press-link"
            :aria-current="active === 'read' ? 'page' : undefined"
            @click="emit('press', 'read')"
          >
            <span class="desktop-only">{{ text('全球', 'Daily ') }}</span
            >{{ text('早晚刊', 'Editions') }}
          </button>
          <button class="ask" @click="emit('assistant')">{{ text('问 AI', 'Ask AI') }}</button>
          <a
            class="contact"
            :href="feedbackUrl"
            target="_blank"
            rel="noopener noreferrer"
            :title="text('在 GitHub 上反馈问题', 'Report an issue on GitHub')"
          >
            {{ text('反馈', 'Feedback') }} ↗
          </a>
        </nav>
      </div>
      <button
        v-if="pilot"
        class="reader-account"
        :aria-label="
          viewer?.membership?.tier === 'pro'
            ? text('我的账户 · HotDay Pro', 'My account · HotDay Pro')
            : undefined
        "
        :class="{ signed: viewer }"
        :data-action="viewer ? 'account' : 'login'"
        aria-haspopup="dialog"
        @click="emit('account')"
      >
        {{
          viewer
            ? viewer.membership?.tier === 'pro'
              ? 'Pro'
              : text('账户', 'Account')
            : text('登录', 'Sign in')
        }}
      </button>
      <button
        class="options"
        :aria-label="text('更多工具', 'More tools')"
        aria-controls="reader-tools"
        :aria-expanded="menuOpen"
        @click="emit('menu', $event)"
      >
        <img width="22" height="22" src="./art/EllipsisHorizontal.svg" alt="" />
      </button>
    </header>
    <div v-if="busy" class="feed-progress" role="status">
      <span class="sr-only">{{ text('正在更新榜单…', 'Updating boards…') }}</span>
    </div>
  </div>
</template>

<style scoped>
.reader-account {
  flex: none;
  min-height: 36px;
  padding: 5px 17px;
  border: 1px solid var(--ink);
  border-radius: 4px;
  font: 500 15px/1.5 var(--sans);
  color: var(--paper);
  background: var(--ink);
}
.reader-account.signed {
  color: var(--ink);
  background: transparent;
}
.reader-account:hover {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--paper);
}
@media (max-width: 760px) {
  .reader-account {
    font-size: 14px;
    padding-inline: 11px;
    min-height: 34px;
  }
  .brand-row:has(.reader-account) .reader-actions .contact {
    display: none;
  }
}
</style>
