<script setup lang="ts">
import { CheckIcon } from '@heroicons/vue/24/outline'
import { useReaderText } from './readerText'
import { pilot, usePreferenceText, type Preferences } from './newsletter'

const prefs = defineModel<Preferences>({ required: true })
const { text } = useReaderText()
const { delivery, format } = usePreferenceText()
const slots = ['both', 'morning', 'evening'] as const
const formats = ['light', 'full', 'brief'] as const
</script>

<template>
  <fieldset>
    <legend>{{ text('接收刊次', 'Editions') }}</legend>
    <div class="options-row" :class="{ editions: pilot }">
      <label v-for="slot in slots" :key="slot">
        <input v-model="prefs.slot" type="radio" name="slot" :value="slot" />
        {{ pilot && slot === 'both' ? text('最新一期', 'Latest') : delivery(slot) }}
      </label>
    </div>
    <label v-if="!pilot" class="days">
      <input v-model="prefs.weekdays" id="weekdays" type="checkbox" />
      {{ text('仅工作日接收（北京时间周一至周五）', 'Weekdays only (Mon–Fri, Beijing time)') }}
    </label>
  </fieldset>
  <fieldset>
    <legend>{{ text('邮件形式', 'Email format') }}</legend>
    <div class="format-list" :class="{ formats: pilot }">
      <label v-for="choice in formats" :key="choice">
        <input v-model="prefs.format" type="radio" name="format" :value="choice" />
        <span>{{ format(choice) }}</span>
        <span class="caption">
          {{
            {
              light: text('正文与 PDF 下载链接', 'Full text and a PDF link'),
              full: text(
                '正文与 PDF 附件，超限时改用链接',
                'Full text and PDF attachment, or a link for large files',
              ),
              brief: text('本期重点与在线阅读链接', 'Highlights and a reading link'),
            }[choice]
          }}
        </span>
        <CheckIcon v-if="pilot && prefs.format === choice" aria-hidden="true" />
      </label>
    </div>
  </fieldset>
</template>

<style scoped>
legend {
  font-weight: 600;
  margin-bottom: 8px;
}
.options-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px clamp(12px, 3vw, 28px);
}
label {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 38px;
  cursor: pointer;
}
label:has(:checked) {
  color: var(--accent);
}
.days {
  margin-top: 2px;
  font-size: 14px;
}
.format-list label {
  display: grid;
  grid-template-columns: auto minmax(3em, max-content) 1fr;
  padding-block: 6px;
}
.caption {
  margin-left: 6px;
}
@media (max-width: 420px) {
  .options-row {
    font-size: 15px;
    gap: 4px 11px;
  }
  label {
    gap: 6px;
  }
  .format-list label {
    grid-template-columns: auto 1fr;
    row-gap: 0;
  }
  .caption {
    grid-column: 2;
    margin-left: 0;
  }
}
.editions {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.editions label,
.formats label {
  position: relative;
  min-height: 44px;
  border-radius: 6px;
}
.editions label {
  justify-content: center;
  background: var(--wash);
  font-size: var(--text-meta);
}
.editions label:has(:checked) {
  background: var(--ink);
  color: var(--paper);
}
.formats label {
  grid-template-columns: minmax(3em, max-content) minmax(0, 1fr) 18px;
  gap: 4px 12px;
  padding: 6px 0;
}
.formats .caption {
  margin: 0;
  grid-column: 2;
  line-height: 21px;
}
.formats svg {
  width: 18px;
  grid-column: 3;
  stroke-width: 2;
}
.editions label:hover {
  filter: brightness(0.93);
}
.formats label:hover {
  color: var(--accent);
}
:is(.formats, .editions) label:has(:focus-visible) {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
:is(.formats, .editions) label input[type='radio'] {
  position: absolute;
  inset: 0;
  opacity: 0;
  width: 100%;
  height: 100%;
  cursor: pointer;
}
@media (max-width: 450px) {
  .formats label {
    grid-template-columns: 1fr 18px;
    row-gap: 1px;
  }
  .formats .caption {
    grid-column: 1;
  }
  .formats svg {
    grid-area: 1/2/3/3;
  }
}
</style>
