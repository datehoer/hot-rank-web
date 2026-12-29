// Run with Node and Playwright against a built demo with its live snapshot.
// node tests/hotday_demo_live.cjs https://demo.hotday.uk/
const assert = require('node:assert/strict')
const { chromium } = require('playwright')

const boardSelector = '.platforms-grid .rank-column'
const storySelector = 'ol li:not(.next-set) a[href^="https://"], ol li:not(.next-set) a[href^="http://"]'
const feedPath = /\/(?:feed\/ranks\.json|rank\/hot)\/?$/

async function checkLive(page, fullFeed = false) {
  const boards = page.locator(boardSelector)
  // The full response may arrive well after the first six pre-rendered boards.
  await boards.nth(fullFeed ? 6 : 5).waitFor({ state: 'visible' })
  await boards.first().locator(storySelector).first().waitFor()
  assert.equal(await page.locator('.feed-status').count(), 0, 'loading screen replaced rankings')
  assert.equal(await page.locator('.mode-link').count(), 0, 'unexpected sample mode')
  assert.equal(await boards.getByText(/向下滚动|Scroll down/).count(), 0)

  const firstSix = await boards.evaluateAll((list, selector) =>
    list.slice(0, 6).map(board => {
      const story = board.querySelector(selector)
      return {
        name: board.querySelector('h2')?.textContent.trim(),
        headline: story?.textContent.trim(),
        href: story?.href,
      }
    }), storySelector)
  assert.equal(new Set(firstSix.map(board => board.name)).size, 6, 'duplicate platform')
  for (const { name, headline, href } of firstSix) {
    assert(name && headline && href, 'missing platform name or linked headline')
    assert.match(new URL(href).protocol, /^https?:$/)
  }

  const layout = await boards.first().evaluate((board, selector) => {
    const headline = getComputedStyle(board.querySelector(selector))
    const list = board.querySelector('ol')
    return {
      text: headline.fontSize,
      lineHeight: headline.lineHeight,
      height: list.clientHeight,
      overflow: getComputedStyle(list).overflowY,
      clipped: document.documentElement.scrollWidth > window.innerWidth,
    }
  }, storySelector)
  assert.deepEqual(layout, {
    text: '16px',
    lineHeight: '26px',
    height: page.viewportSize().width === 390 ? 352 : 390,
    overflow: 'auto',
    clipped: false,
  })
}

async function checkDetail(page) {
  const first = page.locator(boardSelector).first()
  const name = (await first.locator('h2').innerText()).trim()
  const link = await first.locator(storySelector).first().getAttribute('href')
  await first.locator('h2 button').click()
  const detail = page.locator('.board-detail')
  await detail.locator('a.story').first().waitFor()
  assert.equal((await detail.locator('h2').innerText()).trim(), name)
  assert.equal(await detail.locator('a.story').first().getAttribute('href'), link)
  await detail.locator('.back').click()
  await first.waitFor()
  const row = first.locator(storySelector).nth(2)
  const source = await row.evaluate(a => a.href)
  const original = page.url()
  const offset = await first.locator('ol').evaluate(el => el.scrollTop)
  // Exercise a normal click without loading a third-party page.
  const destination = new URL(source)
  destination.hash = ''
  const stub = route => route.fulfill({ contentType: 'text/html', body: '<title>Source</title>' })
  await page.context().route(destination.href, stub)
  try {
    const [popup] = await Promise.all([page.waitForEvent('popup', { timeout: 5000 }), row.click()])
    try {
      await popup.waitForURL(source)
      assert.equal(await popup.evaluate(() => window.opener), null)
      assert.equal(page.url(), original)
      assert.equal(await detail.count(), 0)
      assert.equal(await first.locator('ol').evaluate(el => el.scrollTop), offset)
    } finally {
      await popup.close()
    }
  } finally {
    await page.context().unroute(destination.href, stub)
  }
}

async function checkReadingFlow(page) {
  const trigger = page.locator('.brand-row .options')
  await trigger.click()
  const menu = page.locator('#reader-tools')
  await menu.waitFor()
  await page.locator('#reader-tools:not(.unfold-enter-active)').waitFor()
  const button = await trigger.boundingBox()
  const popup = await menu.boundingBox()
  assert(popup.y >= button.y + button.height && Math.abs(popup.x+popup.width-button.x-button.width)<2,JSON.stringify({button,popup}))
  assert.equal(await page.locator('dialog[open]').count(), 0)
  assert.equal(await menu.locator('.layouts-toggle, .tools-settings, a[href^="#"]').count(), 0)
  assert.doesNotMatch(await menu.innerText(), /切换版式|原稿|预览|打开正式站/)
  assert.equal(await page.title(), 'HotDay 今日热榜')
  await menu.locator('.display').waitFor()
  await page.keyboard.press('Escape')
  await menu.waitFor({ state: 'hidden' })

  const list = page.locator(boardSelector + ' ol').first()
  await list.evaluate(el => { el.scrollTop = el.scrollHeight })
  await list.locator('li').nth(16).waitFor()
  const position = await list.evaluate(el => el.scrollTop)
  assert(position > 0)
  assert.equal(await page.locator(boardSelector + ' ol').nth(1).evaluate(el => el.scrollTop),0)
  assert.equal(await page.getByRole('button', {name:/加载下/}).count(),0)
  await page.locator('.issue-buttons .try').click()
  await page.locator('.read .issue-actions .primary').click()
  await page.locator('.newsletter iframe[data-ready=true]').waitFor()
  await page.locator('.newsletter header button').click()
  await page.locator('.read-title button').click()
  await list.waitFor()
  assert.equal(await list.evaluate(el => el.scrollTop),position)

  await page.locator('.categories button').last().click()
  const footer = page.locator('.edition-end')
  await footer.locator('.category-end').waitFor()
  const groups = await footer.evaluate(el =>
    [...el.children].map(group => group.offsetTop))
  assert.equal(groups.length, 2)
  assert.equal(groups[0] === groups[1], page.viewportSize().width > 760)
  assert.equal(await footer.locator('nav a').getAttribute('href'), 'https://github.com/datehoer/hot-rank-web/issues')
  await footer.getByText('热榜 RSS').click()
  await page.locator('.rss-tool').waitFor()
  await page.keyboard.press('Escape')
  await footer.locator('.category-end button').click()
  await page.locator('.issue-strip').waitFor()
  assert.equal(await list.evaluate(el => el.scrollTop), position)
}

async function runCase(browser, url, width, mode) {
  const context = await browser.newContext({
    viewport: { width, height: width === 390 ? 844 : 1024 },
    javaScriptEnabled: mode !== 'html',
    serviceWorkers: 'block',
  })
  try {
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    page.setDefaultTimeout(90000)
    if (mode === 'html') {
      await context.route('**/*', route =>
        route.request().resourceType() === 'document' ? route.continue() : route.abort())
    }
    if (mode === 'blocked') {
      await context.route(requestUrl => feedPath.test(requestUrl.pathname), route => route.abort())
    }
    // Without deferred scripts, DOMContentLoaded can precede the stylesheet.
    const response = await page.goto(url, { waitUntil: mode === 'html' ? 'load' : 'domcontentloaded' })
    assert(response?.ok(), 'demo did not return a successful response')
    await checkLive(page, mode === 'online')
    if (mode === 'blocked') {
      await checkDetail(page)
      await checkLive(page)
    }
    if (mode === 'online') {
      await checkDetail(page)
      await checkReadingFlow(page)
      for (const hash of ['sample', 'classic', 'journal', 'index', 'live/promo', 'live/manage', 'live/success', 'live/sent']) {
        await page.evaluate(value => { location.hash = value }, hash)
        await page.waitForFunction(() => location.hash === '#live', null, { timeout: 5000 })
        assert.equal(await page.locator('.mode-link, .press-view, .edition-promo, .subscribed-strip').count(), 0)
      }
      await checkLive(page, true)
    }
    assert.deepEqual(errors, [])
    console.log('PASS', mode, width, url)
  } finally {
    await context.close()
  }
}

async function main() {
  assert(process.argv[2], 'Usage: node tests/hotday_demo_live.cjs <demo-url>')
  const url = new URL(process.argv[2])
  assert.match(url.protocol, /^https?:$/)
  url.hash = ''
  const browser = await chromium.launch({ headless: true })
  try {
    await runCase(browser, url.href, 1440, 'html')
    await runCase(browser, url.href, 390, 'blocked')
    await runCase(browser, url.href + '#grid', 1440, 'blocked')
    for (const width of [390, 1440]) await runCase(browser, url.href, width, 'online')
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
