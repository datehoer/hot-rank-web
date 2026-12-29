<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDownIcon } from '@heroicons/vue/16/solid'
import type { HotSection } from '@/api/hotRank'
import { safeExternalUrl } from '@/utils/safeAgentContent'
import { useReaderText } from './readerText'

const { text, updatedText } = useReaderText()
const props = defineProps<{
  sections: HotSection[]
  following: string[]
  updated: string
  wrap: boolean
}>()
const emit = defineEmits<{ open: [section: HotSection]; manage: [] }>()

const filters = ['全部平台', '我的关注'] as const
function filterLabel(name: (typeof filters)[number]) {
  return text(name, name === filters[0] ? 'All platforms' : 'Following')
}
const current = ref<string>(filters[0])
const reader = ref<HTMLElement>()
const platforms = computed(() => props.sections.filter((section) => section.data.length))
const selected = computed(() => platforms.value.find((section) => section.name === current.value))
const favorites = computed(() => current.value === filters[1])
const groups = computed(() => {
  if (selected.value) return [selected.value]
  if (!favorites.value) return platforms.value
  return platforms.value.filter((section) => props.following.includes(section.name))
})

watch(platforms, () => {
  if (!selected.value && !favorites.value) current.value = filters[0]
})

function choose(name: string) {
  current.value = name
  if (reader.value && reader.value.getBoundingClientRect().top < 0) {
    reader.value.scrollIntoView({ block: 'start' })
  }
}
</script>

<template>
  <div ref="reader" class="reader">
    <nav :aria-label="text('选择榜单', 'Choose a ranking')">
      <button
        v-for="filter in filters"
        :key="filter"
        :aria-pressed="current === filter"
        @click="choose(filter)"
      >
        {{ filterLabel(filter) }}
      </button>
      <div class="platforms">
        <button
          v-for="section in platforms"
          :key="section.name"
          :aria-pressed="current === section.name"
          @click="choose(section.name)"
        >
          {{ section.name }}
        </button>
      </div>
    </nav>

    <div>
      <div class="heading">
        <h2>{{ selected ? text('完整榜单', 'Full list') : text('各榜前三', 'Top three') }}</h2>
        <span v-if="updated" class="updated">{{ updatedText(updated) }}</span>
        <label class="picker">
          <select
            :aria-label="text('选择榜单', 'Choose a ranking')"
            :value="current"
            @change="choose(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="filter in filters" :key="filter" :value="filter">
              {{ filterLabel(filter) }}
            </option>
            <option v-for="section in platforms" :key="section.name">{{ section.name }}</option>
          </select>
          <ChevronDownIcon aria-hidden="true" />
        </label>
      </div>

      <div v-if="favorites && !groups.length" class="empty">
        <p>{{ text('还没有关注的榜单', 'You haven’t followed any platforms yet.') }}</p>
        <button @click="emit('manage')">
          {{ text('选择关注的平台', 'Choose platforms to follow') }}
        </button>
      </div>
      <section v-for="section in groups" :key="section.name" class="group-row">
        <h3>
          <button @click="emit('open', section)">{{ section.name }}</button>
        </h3>
        <ol :aria-label="section.name">
          <li
            v-for="(item, index) in selected ? section.data : section.data.slice(0, 3)"
            :key="index"
          >
            <span class="rank">{{ String(index + 1).padStart(2, '0') }}</span>
            <a
              :href="safeExternalUrl(item.hot_url) ?? undefined"
              :class="{ clipped: !wrap }"
              :title="item.hot_label"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ item.hot_label }}
            </a>
          </li>
        </ol>
      </section>
    </div>
  </div>
</template>

<style scoped>
.reader {
  --row: 44px;
  display: grid;
  grid-template-columns: 19% minmax(0, 1fr);
  align-items: start;
  padding: 28px 0 16px;
  color: var(--ink);
}
h2,
h3 {
  font-family: var(--serif);
}
nav {
  position: sticky;
  top: 20px;
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 40px);
  margin: 0 15% 0 -12px;
  font-size: var(--text-body);
  color: var(--muted);
}
.platforms {
  margin-top: 30px;
  overflow-y: auto;
  scrollbar-width: thin;
  overscroll-behavior: contain;
}
nav button {
  position: relative;
  display: block;
  width: 100%;
  min-height: 50px;
  padding: 6px 4px 6px 32px;
  text-align: left;
  overflow-wrap: anywhere;
  outline-offset: -2px;
}
nav button[aria-pressed='true']::before {
  position: absolute;
  content: '';
  top: 50%;
  left: 4px;
  width: 17px;
  height: 2px;
  background: currentColor;
}
nav button[aria-pressed='true'],
button:hover,
a[href]:hover,
.empty button {
  color: var(--accent);
}
.heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
h2 {
  font-size: var(--text-title);
  font-weight: 700;
  letter-spacing: 0.04em;
}
.updated,
.rank {
  color: var(--muted);
  font-variant-numeric: tabular-nums lining-nums;
}
.updated {
  font-size: var(--text-meta);
}
.rank {
  font-family: 'Source Serif 4', serif;
}
.picker {
  display: none;
}
.group-row {
  display: grid;
  grid-template-columns: 19% minmax(0, 1fr);
  padding: 16px 0;
}
.group-row + .group-row {
  border-top: 1px solid var(--rule);
}
h3 {
  color: var(--muted);
  font-size: var(--text-body);
  font-weight: 700;
  padding-right: 14px;
}
h3 button {
  min-height: var(--row);
  padding-block: calc((var(--row) - 1.5em) / 2);
  text-align: left;
  overflow-wrap: anywhere;
}
li {
  display: grid;
  grid-template-columns: 3em minmax(0, 1fr);
  font-size: var(--text-body);
  line-height: 1.5;
}
.rank,
li a {
  padding-block: calc((var(--row) - 1.5em) / 2);
}
li a {
  overflow-wrap: anywhere;
}
.clipped {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
.empty {
  padding-block: 36px;
  color: var(--muted);
}
.empty button {
  min-height: 44px;
}
@media (max-width: 800px) {
  .reader {
    --row: 39px;
    display: block;
    padding-top: 18px;
  }
  nav,
  .updated {
    display: none;
  }
  .heading {
    margin-bottom: 4px;
  }
  .picker {
    display: flex;
    position: relative;
    align-items: center;
    max-width: 52%;
  }
  .picker select {
    width: 100%;
    min-width: 0;
    text-align: right;
    text-align-last: right;
    appearance: none;
    padding-right: 23px;
    min-height: 44px;
    color: var(--ink);
    background: var(--paper);
    text-overflow: ellipsis;
  }
  .picker svg {
    position: absolute;
    right: 0;
    width: 16px;
    pointer-events: none;
  }
  .group-row {
    display: block;
    padding: 10px 0 14px;
  }
  li {
    grid-template-columns: 38px minmax(0, 1fr);
  }
}
</style>
