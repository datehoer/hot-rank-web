import '@/assets/main.css'
import './paper.css'
import { createApp } from 'vue'
import { createI18n } from 'vue-i18n'
import en from '@/locales/en'
import zh from '@/locales/zh'
import HotDayReader from './HotDayReader.vue'

import { normalizeBoards } from './feed'

function initialBoards() {
  try {
    const json = document.getElementById('initial-boards')?.textContent
    return json ? normalizeBoards(JSON.parse(json)) : undefined
  } catch {
    return undefined
  }
}
let language = 'zh'
try {
  if (localStorage.getItem('hotday-review-locale') === 'en') language = 'en'
} catch {
  /* Optional storage */
}
createApp(HotDayReader, { initial: initialBoards() })
  .use(createI18n({ legacy: false, locale: language, fallbackLocale: 'zh', messages: { zh, en } }))
  .mount('#app')
