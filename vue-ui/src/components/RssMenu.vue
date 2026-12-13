<script setup lang="ts">
import { useId } from 'vue'
import { useI18n } from 'vue-i18n'
import { RssIcon } from '@heroicons/vue/16/solid'
import ToolButton from './ToolButton.vue'

const { t } = useI18n()
const id = useId()
const supportsPopover = 'popover' in HTMLElement.prototype
</script>

<template>
  <ToolButton v-if="supportsPopover" :label="t('app.rss')" :popovertarget="id">
    <RssIcon />
  </ToolButton>
  <!-- Older browsers show both links inline. -->
  <div
    :id="id"
    popover
    class="rounded border border-gray-200 bg-white p-2 text-sm text-black shadow-lg dark:border-gray-700 dark:bg-gray-800 dark:text-white"
  >
    <a
      v-for="(label, path) in { feed_with_ai: 'aiRss', feed: 'standardRss' }"
      :key="path"
      :href="'/' + path"
      target="_blank"
      rel="noopener noreferrer"
      class="block rounded px-3 py-2 hover:bg-gray-100 dark:hover:bg-gray-700"
    >
      {{ t('app.' + label) }}
    </a>
  </div>
</template>

<style scoped>
[popover] {
  margin: auto;
}
@supports (position-area: bottom) {
  [popover] {
    inset: auto;
    position-area: bottom span-left;
    position-try-fallbacks: flip-inline, flip-block;
    margin: 0.25rem 0;
    justify-self: end;
  }
}
</style>
