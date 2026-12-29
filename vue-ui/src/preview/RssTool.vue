<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ArrowUpRightIcon, CheckIcon, DocumentDuplicateIcon } from '@heroicons/vue/24/outline'
import ToolSheet from './ToolSheet.vue'
import { useReaderText } from './readerText'

const emit = defineEmits<{ close: [] }>()
const { text } = useReaderText()
const sources = computed(() => [
  { title: text('标准 RSS', 'Standard RSS'), url: 'https://www.hotday.uk/feed' },
  { title: text('AI 增强 RSS', 'AI-enhanced RSS'), url: 'https://www.hotday.uk/feed_with_ai' },
])
const copied = ref('')
const failed = ref('')
let timer: ReturnType<typeof setTimeout>
async function copy(url: string) {
  try {
    await navigator.clipboard.writeText(url)
    failed.value = ''
    copied.value = url
    clearTimeout(timer)
    timer = setTimeout(() => (copied.value = ''), 2000)
  } catch {
    copied.value = ''
    failed.value = url
  }
}
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <ToolSheet
    class="rss-tool"
    :title="text('RSS 订阅', 'RSS feeds')"
    :description="
      text(
        '复制订阅地址，粘贴到你的 RSS 阅读器。',
        'Copy a feed URL and paste it into your RSS reader.',
      )
    "
    @close="emit('close')"
  >
    <section v-for="source in sources" :key="source.url">
      <div>
        <a :href="source.url" target="_blank" rel="noopener noreferrer">
          {{ source.title }}<ArrowUpRightIcon aria-hidden="true" />
        </a>
        <p class="url">{{ source.url }}</p>
        <p v-if="failed === source.url" role="alert">
          {{ text('请选中上方地址手动复制。', 'Select the URL above and copy it manually.') }}
        </p>
      </div>
      <button
        type="button"
        :aria-label="text('复制', 'Copy ') + source.title + text(' 订阅地址', ' URL')"
        :class="{ copied: copied === source.url }"
        @click="copy(source.url)"
      >
        <CheckIcon v-if="copied === source.url" aria-hidden="true" />
        <DocumentDuplicateIcon v-else aria-hidden="true" />
        <span>{{ copied === source.url ? text('已复制', 'Copied') : text('复制', 'Copy') }}</span>
      </button>
    </section>
    <span role="status" class="sr-only">{{
      copied ? text('订阅地址已复制', 'Feed URL copied') : ''
    }}</span>
  </ToolSheet>
</template>

<style scoped>
section {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 16px;
  border-top: 1px solid var(--rule);
}
section + section {
  margin-top: 16px;
}
a,
button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
}
a svg {
  width: 16px;
  color: var(--muted);
}
p {
  margin-top: 3px;
  font-size: var(--text-meta);
  line-height: 22px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.url {
  user-select: all;
}
button {
  flex: none;
  justify-content: center;
  width: 92px;
  min-height: 42px;
  border-radius: 6px;
  background: var(--wash);
  font-size: var(--text-meta);
}
button svg {
  width: 18px;
}
a:hover,
a:hover svg,
button:hover,
.copied,
[role='alert'] {
  color: var(--accent);
}
@media (max-width: 450px) {
  button {
    width: 44px;
    min-height: 44px;
  }
  button span {
    display: none;
  }
}
@media (max-width: 370px) {
  section {
    display: grid;
    grid-template-columns: 1fr auto;
    row-gap: 0;
    padding-top: 10px;
  }
  section > div {
    display: contents;
  }
  p {
    grid-column: 1 / -1;
  }
  button {
    grid-area: 1 / 2;
    background: transparent;
  }
}
</style>
