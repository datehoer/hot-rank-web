<script setup lang="ts">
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
    <div class="options-row">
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
    <div class="format-list">
      <label v-for="choice in formats" :key="choice">
        <input v-model="prefs.format" type="radio" name="format" :value="choice" />
        {{ format(choice) }}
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
</style>
