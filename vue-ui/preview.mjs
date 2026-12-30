import { build, createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { cpSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

// A separate Vite root keeps the preview out of the public site's HTML and dist.
const here = (path) => fileURLToPath(new URL(path, import.meta.url))
const local = process.env.HOTDAY_SANDBOX === '1'
const reader = local ? '../.press-local/reader' : './dist-review'
const renderer = local ? '../.press-local/renderer' : './dist-renderer'
const config = {
  root: here('./src/preview'),
  configFile: false,
  envDir: local ? false : here('./'),
  mode: 'production',
  plugins: [vue()],
  resolve: { alias: { '@': here('./src') } },
  build: { assetsInlineLimit: 0, outDir: here(reader), emptyOutDir: true },
}
if (process.argv[2] === 'dev') {
  const server = await createServer(config)
  await server.listen()
  server.printUrls()
} else {
  await build(config)
  cpSync(here('./src/preview/fonts'), here(reader + '/licenses'), {
    recursive: true,
    filter: (path) => !path.endsWith('.woff2'),
  })
}

// Keep the server renderer outside the public static files.
if (process.argv[2] === 'snapshot') {
  await build({
    ...config,
    plugins: [vue()],
    ssr: { noExternal: true },
    build: {
      ...config.build,
      ssr: here('./src/preview/snapshot.ts'),
      outDir: here(renderer),
      rollupOptions: { output: { entryFileNames: 'snapshot.mjs' } },
    },
  })
  // One response can now paint the rankings even when requests for assets stall.
  const html = readFileSync(here(reader + '/index.html'), 'utf8')
  const template = html.replace(
    /<link rel="stylesheet"[^>]*href="(\/assets\/[\w.-]+\.css)"[^>]*>/g,
    (_, asset) => `<style>${readFileSync(here(reader + asset), 'utf8')}</style>`,
  )
  if (template === html) throw new Error('Missing demo stylesheet')
  writeFileSync(here(renderer + '/index.html'), template)
}
