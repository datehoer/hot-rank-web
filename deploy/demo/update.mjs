// Run next to the built snapshot.mjs and the unrendered index.html template.
import { readFile, writeFile, rename, rm } from 'node:fs/promises'
import { join } from 'node:path'
import { snapshot } from './snapshot.mjs'

const dir = process.env.DEMO_FEED_DIR || '/var/www/demo.hotday.uk/feed'
const api = process.env.HOTDAY_RANK_URL || 'http://127.0.0.1:7546/rank/hot'

async function replace(name, body) {
  const path = join(dir, name)
  const temp = path + '.tmp-' + process.pid
  try {
    await writeFile(temp, body, { mode: 0o644, flag: 'wx' })
    await rename(temp, path)
  } finally {
    await rm(temp, { force: true })
  }
}

const response = await fetch(api, { signal: AbortSignal.timeout(30000), redirect: 'error' })
if (!response.ok) throw new Error('Rank request failed: ' + response.status)
const template = await readFile(new URL('./index.html', import.meta.url), 'utf8')
// Only the hosted Demo has the same-origin newsletter service. Keep the plain
// reader build and local snapshot fixtures independent of it.
const pilot = template.replace(/<html(?=\s|>)/, '<html data-newsletter="on" data-pilot="on"')
if (pilot === template) throw new Error('Missing HTML root in Demo template')
const { index, boards } = await snapshot(pilot, await response.json())
await replace('ranks.json', JSON.stringify({ fetchedAt: Date.now(), boards }))
await replace('index.html', index)
console.log('Refreshed HotDay demo with %d platforms', boards.length)
