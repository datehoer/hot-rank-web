<script setup lang="ts">
import AppDialog from './AppDialog.vue'
import { useI18n } from 'vue-i18n'

import type { TodayNewsItem } from '@/api/hotRank'

defineProps<{
  show: boolean
  loading: boolean
  error: string | null
  newsItems: TodayNewsItem[]
  expandedItems: number[]
}>()

const emit = defineEmits(['close', 'retry', 'toggle'])
const { t } = useI18n()
</script>

<template>
  <AppDialog v-if="show" :title="t('app.todayNews')" class="max-w-3xl" @close="emit('close')">
    <div v-if="loading" role="status" class="text-center py-8 text-gray-600 dark:text-gray-400">
      {{ t('app.loading') }}
    </div>
    <div v-else-if="error" role="alert" class="text-center py-8">
      <div class="text-red-600 text-sm mb-2">{{ error }}</div>
      <button
        class="border px-3 py-1 text-sm hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
        @click="emit('retry')"
      >
        {{ t('app.retryLoad') }}
      </button>
    </div>
    <div v-else-if="newsItems.length > 0" class="space-y-6">
      <div
        v-for="(news, index) in newsItems"
        :key="news.hot_label"
        class="border-b dark:border-gray-700 pb-4"
      >
        <div class="flex items-center gap-2 mb-1 justify-between">
          <a
            :href="news.hot_url || undefined"
            target="_blank"
            rel="noopener"
            class="font-bold text-base hover:underline min-w-0"
            :title="news.hot_label"
          >
            {{ news.hot_label }}
          </a>
          <span
            v-if="news.hot_tag"
            class="ml-2 px-2 py-0.5 text-xs bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-300 rounded"
          >
            {{ news.hot_tag }}
          </span>
        </div>
        <div class="text-sm text-gray-700 dark:text-gray-300 mb-2">
          {{ news.hot_content }}
        </div>
        <button
          class="min-h-8 text-xs text-blue-700 dark:text-blue-300 hover:underline"
          :aria-expanded="expandedItems.includes(index)"
          @click="emit('toggle', index)"
        >
          {{ expandedItems.includes(index) ? t('app.collapseFullText') : t('app.expandFullText') }}
        </button>
        <div
          v-if="expandedItems.includes(index)"
          class="mt-2 overflow-x-auto whitespace-pre-line text-xs text-gray-800 dark:text-gray-300 bg-gray-50 dark:bg-gray-700 p-2 rounded"
        >
          <div v-html="news.content"></div>
        </div>
      </div>
    </div>
    <div v-else class="text-center py-8 text-gray-500 dark:text-gray-400">
      {{ t('app.noTodayNews') }}
    </div>
  </AppDialog>
</template>
