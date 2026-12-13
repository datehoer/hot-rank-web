<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { XMarkIcon } from '@heroicons/vue/16/solid'
import { useI18n } from 'vue-i18n'

defineProps({ title: { type: String, required: true } })
defineEmits(['close'])
const { t } = useI18n()
const dialog = ref<HTMLDialogElement | null>(null)
const titleId = useId()

onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())

// Safari versions without closedby still need to distinguish padding from the backdrop.
function dismissBackdrop(event: MouseEvent) {
  const el = dialog.value
  if (!el || 'closedBy' in HTMLDialogElement.prototype) return
  const { left, right, top, bottom } = el.getBoundingClientRect()
  if (
    event.clientX < left ||
    event.clientX > right ||
    event.clientY < top ||
    event.clientY > bottom
  ) {
    el.close()
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    :aria-labelledby="titleId"
    closedby="any"
    class="m-auto w-[calc(100%-2rem)] max-h-[90dvh] overflow-y-auto rounded-lg bg-white p-4 font-mono text-black dark:bg-gray-800 dark:text-white sm:p-6"
    @click.self="dismissBackdrop"
    @close="$emit('close')"
  >
    <header class="mb-4 flex items-center justify-between gap-2">
      <h1 :id="titleId" class="text-lg font-bold">&gt; {{ title }}</h1>
      <button
        type="button"
        :aria-label="t('app.close')"
        class="shrink-0 rounded p-2 hover:bg-gray-100 dark:hover:bg-gray-700"
        @click="dialog?.close()"
      >
        <XMarkIcon class="h-5 w-5" />
      </button>
    </header>
    <slot />
  </dialog>
</template>

<style scoped>
dialog:modal {
  overscroll-behavior: contain;
  overflow-wrap: anywhere;
}
dialog::backdrop {
  background: rgb(0 0 0 / 50%);
}
</style>
