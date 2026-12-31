<script setup lang="ts">
import { ref } from 'vue'
import ToolSheet from './ToolSheet.vue'
import { useReaderText } from './readerText'
const { text } = useReaderText()
const props = defineProps<{ columns: number; wrap: boolean; dark: boolean }>()
const original = { ...props }
const draft = ref({ ...original })
function save() {
  // Keep changes from another device to fields this dialog didn't edit.
  const value = <K extends keyof typeof original>(key: K) =>
    draft.value[key] === original[key] ? props[key] : draft.value[key]
  emit('save', value('columns'), value('wrap'), value('dark'))
}
const emit = defineEmits<{
  close: []
  cancel: []
  save: [columns: number, wrap: boolean, dark: boolean]
}>()
</script>
<template>
  <ToolSheet :title="text('显示设置', 'Display settings')" @close="emit('close')">
    <form class="display-form" @submit.prevent="save">
      <fieldset>
        <legend>{{ text('榜单列数', 'Board columns') }}</legend>
        <p>{{ text('屏幕较窄时会自动减少列数。', 'Narrow screens show fewer columns.') }}</p>
        <div class="columns">
          <button
            type="button"
            v-for="i in 6"
            :key="i"
            :aria-pressed="draft.columns === i"
            @click="draft.columns = i"
          >
            {{ i }}
          </button>
        </div>
        <button
          type="button"
          class="auto-columns"
          :aria-pressed="draft.columns === 0"
          @click="draft.columns = 0"
        >
          {{ text('自动适应屏幕', 'Fit to screen') }}
        </button>
      </fieldset>
      <section>
        <button
          type="button"
          role="switch"
          :aria-checked="draft.wrap"
          @click="draft.wrap = !draft.wrap"
        >
          {{ text('标题换行', 'Wrap headlines') }}<span />
        </button>
        <button
          type="button"
          role="switch"
          :aria-checked="draft.dark"
          @click="draft.dark = !draft.dark"
        >
          {{ text('深色模式', 'Dark mode') }}<span />
        </button>
      </section>
      <footer>
        <button type="button" @click="emit('cancel')">{{ text('取消', 'Cancel') }}</button
        ><button class="save">{{ text('保存', 'Save') }}</button>
      </footer>
    </form>
  </ToolSheet>
</template>
<style scoped>
fieldset {
  min-width: 0;
}
legend {
  font-weight: 500;
}
p {
  margin: 10px 0 16px;
  line-height: 22px;
  font-size: var(--text-meta);
  color: var(--muted);
}
.columns {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 14px;
}
.columns button,
.auto-columns,
footer button {
  height: 44px;
  border-radius: 6px;
  background: var(--wash);
}
[aria-pressed='true'],
.save {
  background: var(--ink) !important;
  color: var(--paper);
}
.auto-columns {
  width: 100%;
  margin-top: 10px;
}
section {
  margin: 26px 0 20px;
  padding: 20px 0;
  border-block: 1px solid var(--rule);
}
section button,
footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}
section button {
  min-height: 52px;
}
section span {
  width: 44px;
  height: 26px;
  padding: 3px;
  background: #78746d;
  border-radius: 15px;
}
section span:after {
  content: '';
  display: block;
  background: white;
  width: 20px;
  height: 20px;
  border-radius: 50%;
}
[aria-checked='true'] span {
  background: var(--accent);
}
[aria-checked='true'] span:after {
  transform: translateX(18px);
}
footer {
  height: 44px;
}
footer button {
  height: 42px;
  padding: 0 18px;
}
@media (max-width: 760px) {
  .columns {
    gap: clamp(6px, 2.87vw, 11.2px);
  }
  section button {
    min-height: 48px;
  }
}
.auto-columns:hover,
.columns button:hover,
footer button:hover {
  filter: brightness(0.93);
}
section button:hover {
  color: var(--accent);
}
@media (prefers-reduced-motion: no-preference) {
  section span:after {
    transition: transform 0.16s;
  }
}
</style>
