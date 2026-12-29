<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useReaderText } from './readerText'
const { text } = useReaderText()
const emit = defineEmits<{ close: []; navigate: [page: 'read' | 'subscribe']; snooze: [] }>()
const dialog = ref<HTMLDialogElement>()
onMounted(() => dialog.value?.showModal())
</script>
<template>
  <dialog
    ref="dialog"
    class="edition-promo"
    aria-labelledby="promo-title"
    @cancel.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <div>
      <header>
        HotDay　/　{{ text('全球早晚刊', 'Daily editions') }}
        <button :aria-label="text('关闭', 'Close')" @click="emit('close')">
          <img src="./art/ReaderXMark.svg" alt="" />
        </button>
      </header>
      <div class="promo-cover">
        <span>HotDay <b>pm</b></span
        >{{ text('第 013 期', 'No. 013') }}　 /　 2026.12.20
      </div>
      <h2 id="promo-title">{{ text('把今天的新闻带走', 'Take today’s news with you') }}</h2>
      <p>
        {{
          text(
            '邮件里有 32 篇新闻简报和原文链接，另附 33 页 PDF。先看看本期的封面故事。',
            'Get 32 briefs with source links and a 33-page PDF. Preview the cover story.',
          )
        }}
      </p>
      <div class="promo-actions">
        <button @click="emit('navigate', 'read')">
          {{ text('试读本期', 'Read issue') }}<img src="./art/ArrowRight1.svg" alt="" />
        </button>
        <button @click="emit('navigate', 'subscribe')">
          {{ text('订阅早晚刊', 'Subscribe') }}
        </button>
      </div>
      <button class="snooze" @click="emit('snooze')">
        {{ text('7 天内不再显示', 'Hide for 7 days') }}
      </button>
    </div>
  </dialog>
</template>
<style scoped>
dialog {
  background: #fffefc;
  color: var(--ink);
  border: 0;
  border-radius: 12px;
  margin: auto;
  width: min(540px, 100% - 28px);
  max-width: none;
  padding: 0;
  font: var(--text-body) / 26px var(--sans);
}
.dark dialog {
  background: var(--paper);
}
dialog::backdrop {
  background: #19181550;
}
dialog > div {
  padding: 30px 36px 24px;
  display: grid;
  gap: 20px;
}
header,
.promo-actions,
.promo-actions button {
  display: flex;
  align-items: center;
  color: var(--accent);
}
header {
  justify-content: space-between;
  font: 500 16px/24px var(--serif);
}
header button {
  padding: 10px;
  margin: -10px;
}
.promo-cover {
  display: grid;
  place-content: center;
  text-align: center;
  height: 140px;
  background: #ffedc9;
  color: #11243e;
  font-size: 13px;
  font-weight: 500;
}
.promo-cover span {
  font:
    39px/50px 'DM Serif Display',
    serif;
  letter-spacing: -1.6px;
}
b {
  color: #ac321d;
  vertical-align: middle;
  font: 700 20px/30px var(--serif);
  letter-spacing: 0;
}
h2 {
  font: 900 23px/34px var(--serif);
}
p {
  color: var(--muted);
}
.promo-actions {
  gap: 20px;
}
.promo-actions button {
  min-height: 44px;
}
.promo-actions button:first-child {
  padding: 0 18px;
  background: #11243e;
  color: white;
  gap: 10px;
  border-radius: 5px;
}
.snooze {
  color: var(--grey);
  font-size: var(--text-meta);
  justify-self: start;
  text-align: left;
  min-height: 40px;
  margin-block: -8px;
}
button:hover {
  text-decoration: underline;
}
@media (max-width: 760px) {
  dialog > div {
    padding: 24px 22px;
    gap: 18px;
  }
  header {
    min-height: 24px;
  }
}
</style>
