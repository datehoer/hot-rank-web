// This entry is built for the demo's scheduled job, never served to browsers.
import { createSSRApp } from 'vue'
import { createI18n } from 'vue-i18n'
import zh from '@/locales/zh'
import { renderToString } from 'vue/server-renderer'
import HotDayReader from './HotDayReader.vue'
import { normalizeBoards } from './feed'

export async function snapshot(template: string, response: { code: number; data: unknown }) {
  if (response?.code !== 200 || !Array.isArray(response.data))
    throw new Error('Invalid rank response')
  const boards = normalizeBoards(response.data)
  if (
    boards.length < 6 ||
    boards.some((board) =>
      board.data.some((item) => typeof item.hot_label !== 'string' || !item.hot_label.trim()),
    )
  ) {
    throw new Error('Incomplete rank data')
  }
  const initial = boards.slice(0, 6)
  const app = createSSRApp(HotDayReader, { initial })
  app.use(createI18n({ legacy: false, locale: 'zh', messages: { zh } }))
  const html = await renderToString(app)
  const marker = '<div id="app"></div>'
  if (!template.includes(marker) || !html.includes('rank-column'))
    throw new Error('Invalid page template')
  const json = JSON.stringify(initial).replace(/</g, '\\u003c')
  return {
    index: template.replace(
      marker,
      () =>
        `<div id="app">${html}</div><script id="initial-boards" type="application/json">${json}</script>`,
    ),
    boards,
  }
}
