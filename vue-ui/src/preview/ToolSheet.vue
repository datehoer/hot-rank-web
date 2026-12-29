<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { useReaderText } from './readerText'
const { text } = useReaderText()
defineOptions({ inheritAttrs: false })
defineProps<{ title: string; description?: string; wide?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const label = useId()
onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())
function backdrop(event: MouseEvent) {
  const b = dialog.value?.getBoundingClientRect()
  if (
    b &&
    (event.clientX < b.left ||
      event.clientX > b.right ||
      event.clientY < b.top ||
      event.clientY > b.bottom)
  )
    emit('close')
}
</script>
<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      v-bind="$attrs"
      class="tool-sheet"
      autofocus
      :class="{ wide }"
      :aria-labelledby="label"
      :aria-describedby="description ? label + '-description' : undefined"
      @cancel.prevent="emit('close')"
      @click.self="backdrop"
    >
      <header>
        <h2 :id="label">{{ title }}</h2>
        <button type="button" :aria-label="text('关闭', 'Close')" @click="emit('close')">
          <img width="22" height="22" src="./tools/player-XMark.svg" alt="" />
        </button>
      </header>
      <p v-if="description" :id="label + '-description'">{{ description }}</p>
      <slot />
    </dialog>
  </Teleport>
</template>
<style scoped>
.tool-sheet {
  --wash: #f0eee8;
  --highlight: #f7eae4;
  width: min(504px, 100% - 24px);
  max-width: none;
  max-height: calc(100dvh - 24px);
  margin: auto;
  padding: 30px 32px;
  border: 0;
  border-radius: 12px;
  background: #fffefc;
  color: var(--ink);
  font: 400 var(--text-body) / 26px var(--sans);
  overscroll-behavior: contain;
}
.tool-sheet[open] {
  display: flex;
  flex-direction: column;
  /* The dialog itself gets initial focus. Its controls retain their focus rings. */
  outline: none;
}
.wide {
  width: min(590px, 100% - 24px);
}
/* Keep the following search field still as results are filtered. */
:slotted(.choices),
:slotted(.notice) {
  height: clamp(100px, 100dvh - 228px, 450px);
  align-content: start;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}
:slotted(.notice) {
  padding: 32px 0;
}
.tool-sheet::backdrop {
  background: rgb(25 24 21 / 28%);
}
.dark .tool-sheet {
  --wash: #383631;
  --highlight: #4c3029;
  background: #252420;
}
.dark .tool-sheet header img {
  filter: invert(1);
}
header {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 40px;
  margin-bottom: 20px;
}
header button {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  margin: -2px -11px -2px 0;
  border-radius: 50%;
}
header button:hover {
  background: var(--wash);
}
h2 {
  font: 700 var(--text-title) / 40px var(--serif);
}
header + p {
  margin: -14px 0 18px;
  color: var(--muted);
  font-size: var(--text-meta);
  line-height: 22px;
}
@media (max-width: 760px) {
  .tool-sheet {
    padding: 22px 20px;
    margin: auto auto max(12px, env(safe-area-inset-bottom));
    max-height: calc(100dvh - 28px - env(safe-area-inset-bottom));
    border-radius: 14px;
  }
  header {
    min-height: 38px;
  }
  header button {
    margin-block: -3px;
  }
  h2 {
    line-height: 34px;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .tool-sheet[open] {
    animation: show 0.18s ease-out;
  }
  @keyframes show {
    from {
      opacity: 0;
      transform: translateY(10px);
    }
  }
}
</style>
