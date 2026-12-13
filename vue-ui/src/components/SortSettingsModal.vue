<script setup lang="ts">
import AppDialog from './AppDialog.vue'
import { nextTick, ref } from 'vue'
import { Bars3Icon, ChevronLeftIcon, ChevronRightIcon, XMarkIcon } from '@heroicons/vue/16/solid'
import { useI18n } from 'vue-i18n'

import type { HotSection } from '@/api/hotRank'

defineProps<{
  show: boolean
  sections: HotSection[]
  draggedIndex: number
}>()

const emit = defineEmits([
  'close',
  'reset',
  'remove',
  'move',
  'drag-start',
  'drag-over',
  'drop',
  'drag-end',
  'drag-enter',
  'drag-leave',
])
const { t } = useI18n()
const announcement = ref('')

async function move(event: MouseEvent, name: string, from: number, to: number) {
  const button = event.currentTarget
  emit('move', from, to)
  await nextTick()
  // Reordering keyed nodes can move focus off the button in some browsers.
  if (button instanceof HTMLButtonElement) button.focus()
  announcement.value = t('app.moved', { name, position: to + 1 })
}
</script>

<template>
  <AppDialog v-if="show" :title="t('app.sort')" class="max-w-2xl" @close="emit('close')">
    <div class="space-y-4">
      <div class="text-sm text-gray-600 dark:text-gray-400 mb-4">
        {{ t('app.sortDescription') }}
      </div>

      <p class="sr-only" role="status">{{ announcement }}</p>
      <div class="flex flex-wrap gap-3">
        <div
          v-for="(section, index) in sections"
          :key="section.name"
          :draggable="true"
          class="flex max-w-full items-center px-2 py-1.5 border border-black dark:border-gray-400 bg-white dark:bg-gray-700 cursor-move hover:bg-gray-50 dark:hover:bg-gray-700 transition-all duration-200 select-none text-xs"
          :class="{
            'opacity-50 transform scale-95': draggedIndex === index,
            'shadow-md': draggedIndex !== index,
          }"
          @dragstart="emit('drag-start', $event, index)"
          @dragover="emit('drag-over', $event)"
          @drop="emit('drop', $event, index)"
          @dragend="emit('drag-end')"
          @dragenter="emit('drag-enter', $event)"
          @dragleave="emit('drag-leave', $event)"
        >
          <Bars3Icon class="h-3 w-3 text-gray-400 mr-1.5 flex-shrink-0" />
          <div class="flex min-w-0 items-center gap-1.5">
            <span class="font-medium">{{ section.name }}</span>
            <span
              class="text-xs text-gray-600 dark:text-gray-300 bg-gray-100 dark:bg-gray-700 px-1.5 py-0.5 rounded-full leading-none"
            >
              {{ section.data?.length || 0 }}
            </span>
          </div>
          <button
            v-for="step in [-1, 1]"
            :key="step"
            type="button"
            class="shrink-0 rounded p-1.5 hover:bg-gray-200 aria-disabled:opacity-30 dark:hover:bg-gray-600"
            :aria-disabled="index + step < 0 || index + step >= sections.length"
            :title="t(step < 0 ? 'app.earlier' : 'app.later', { name: section.name })"
            :aria-label="t(step < 0 ? 'app.earlier' : 'app.later', { name: section.name })"
            @click="
              index + step >= 0 &&
              index + step < sections.length &&
              move($event, section.name, index, index + step)
            "
          >
            <ChevronLeftIcon v-if="step < 0" class="h-4 w-4" />
            <ChevronRightIcon v-else class="h-4 w-4" />
          </button>
          <button
            class="shrink-0 p-1.5 hover:text-red-600"
            :title="t('app.hide', { name: section.name })"
            :aria-label="t('app.hide', { name: section.name })"
            @click.stop="emit('remove', index)"
          >
            <XMarkIcon class="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>

    <div class="mt-6 flex justify-end space-x-2">
      <button
        class="px-4 py-2 text-sm border hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
        @click="emit('reset')"
      >
        {{ t('app.reset') }}
      </button>
      <button
        class="px-4 py-2 text-sm bg-black text-white hover:bg-gray-800 dark:bg-gray-700 dark:hover:bg-gray-600"
        @click="emit('close')"
      >
        {{ t('app.confirm') }}
      </button>
    </div>
  </AppDialog>
</template>
