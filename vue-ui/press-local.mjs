// Isolate the local reader from production Vite environment files and output.
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { readFileSync, writeFileSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
const here = (path) => fileURLToPath(new URL(path, import.meta.url))
const result = spawnSync(process.execPath, [here('preview.mjs'), 'snapshot'], {
  cwd: here('./'),
  env: { ...process.env, VITE_API_BASE_URL: '/local', HOTDAY_SANDBOX: '1' },
  stdio: 'inherit',
})
if (result.status !== 0) process.exit(1)
const { snapshot } = await import('../.press-local/renderer/snapshot.mjs')
const template = readFileSync(here('../.press-local/renderer/index.html'), 'utf8')
const samples = JSON.parse(readFileSync(here('src/preview/samples.json'), 'utf8'))
// The read-only Demo regressions scroll past 4,000 px and row 32.
const longFeed = Array.from({ length: 54 }, (_, i) => {
  const board = samples[i % samples.length]
  return {
    name: board.name + (i < samples.length ? '' : ' · ' + (i + 1)),
    titles: [...board.titles, ...samples[(i + 1) % samples.length].titles],
  }
})
const response = {
  code: 200,
  data: longFeed.map(({ name, titles }, i) => ({
    name,
    data: titles.map((hot_label, j) => ({
      hot_label,
      hot_value: titles.length - j,
      hot_url: 'https://example.test/rank/' + i + '/' + j,
    })),
  })),
}
const { index, boards } = await snapshot(template, response)
writeFileSync(here('../.press-local/renderer/ranks.json'), JSON.stringify(boards))
writeFileSync(here('../.press-local/renderer/initial.html'), index)
await build({
  root: here('src/press-admin'),
  configFile: false,
  envDir: false,
  plugins: [vue()],
  base: '/admin-ui/',
  build: { outDir: here('../.press-local/admin'), emptyOutDir: true },
})
