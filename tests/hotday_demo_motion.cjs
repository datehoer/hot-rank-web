// Regression tests with motion enabled. Exercise long lists and browser history
// on a built preview. Fixtures isolate server timing from layout changes.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert/strict");
async function check(m) {
  const browser = m
    ? await webkit.launch({ executablePath: process.env.WEBKIT_PATH })
    : await chromium.launch({ ignoreDefaultArgs: ["--hide-scrollbars"] });
  try {
    const page = await browser.newPage({
      viewport: m ? { width: 390, height: 844 } : { width: 1440, height: 1024 },
      isMobile: m,
      hasTouch: m,
      reducedMotion: "no-preference",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(15000);
    const first = (s) => page.locator(s).first(),
      click = (s) => first(s).click(),
      back = async (selector) => {
        await page.goBack();
        await first(selector).waitFor();
        await settle();
      };
    const settle = () =>
      page.evaluate(async () => {
        await new Promise((r) =>
          requestAnimationFrame(() => requestAnimationFrame(r)),
        );
        await Promise.allSettled(
          document
            .getAnimations()
            .filter((a) => a.effect?.getTiming().iterations !== Infinity)
            .map((a) => a.finished),
        );
      });
    const measure = async (s) => {
      await settle();
      return first(s).evaluate((el) => {
        const r = el.getBoundingClientRect();
        return [r.x, r.y, r.width, r.height, window.scrollY];
      });
    };
    const menu = async (name) => {
      await click(".options");
      await page
        .locator(".tools-main button")
        .filter({ hasText: name })
        .click();
    };
    const route = async (url, json) =>
      page.route(url, (r) =>
        r.fulfill({ json, headers: { "access-control-allow-origin": "*" } }),
      );
    await route("**/agent/config/sources", {
      sources: ["B站热榜"],
      default_selected: ["B站热榜"],
      labels: {},
    });
    await route("**/yellowCalendar", {
      code: 200,
      data: {
        gregorian_calendar: "2026年12月24日",
        lunar_calendar: "冬月十六",
        good_actions: ["阅读"],
        bad_actions: [],
      },
    });
    await route("**/todayTopNews", {
      code: 200,
      data: Array.from({ length: 8 }, (_, i) => ({
        hot_label: "要闻" + i,
        hot_content: "摘要",
        content: "展开的要闻内容。".repeat(120),
        hot_tag: "资讯",
        hot_url: "",
      })),
    });
    await page.goto(process.argv[2], {
      waitUntil: "domcontentloaded",
      timeout: 60000,
    });
    await page.locator(".rank-column").nth(6).waitFor({ timeout: 60000 });
    await page.evaluate(() => document.fonts.ready);
    const list = first(".rank-column ol");
    const offset = (loc) => loc.evaluate((el) => el.scrollTop);
    await list.evaluate((el) => (el.scrollTop = el.scrollHeight));
    await list.locator("li").nth(16).waitFor();
    const rankTop = await offset(list);
    await click(".categories button:nth-child(4)");
    await first(".category-end").waitFor();
    await back(".issue-strip");
    assert.equal(await offset(list), rankTop, "category return lost rank");
    await click(".rank-column h2 button");
    const full = first(".board-detail ol");
    await full.waitFor();
    await settle();
    await full.evaluate((el) => (el.scrollTop = el.scrollHeight));
    await full.locator("li").nth(32).waitFor();
    const detailTop = await offset(full);
    await click(".brand-row .press-link");
    await first(".read-title").waitFor();
    await back(".board-detail");
    assert.equal(await offset(full), detailTop, "detail rewind");
    await click(".board-detail .back");
    await list.waitFor();
    await settle();
    assert.equal(await offset(list), rankTop, "detail return lost rank");
    await page.evaluate(() => window.scrollTo(0, 4800));
    const base = await measure(".platforms-grid");
    assert(base[4] > 4000);
    if (m) await menu("问 AI");
    else await click(".brand-row .ask");
    await first(".ed-assistant").waitFor();
    assert.deepEqual(await measure(".platforms-grid"), base, "AI shifted list");
    await click(".ed-picker");
    await click(".ed-sources header button");
    await click(m ? ".ed-back" : ".ed-close");
    await first(".ed-assistant").waitFor({ state: "detached" });
    assert.deepEqual(await measure(".platforms-grid"), base, "AI return");
    await menu("日历与黄历");
    const calendar = await measure(".calendar-tool");
    for (let i = 0; i < 13; i++) {
      await click(".month .next");
      assert.deepEqual(
        await measure(".calendar-tool"),
        calendar,
        "month moved calendar",
      );
    }
    await click(".calendar-tool .close");
    await menu("管理关注");
    const search = await measure(".platform-search");
    for (const q of ["B站", "zzz-no-match", ""]) {
      await first(".platform-search").fill(q);
      assert.deepEqual(
        await measure(".platform-search"),
        search,
        "input shifted",
      );
    }
    await click(".tool-sheet header button");
    await menu("显示设置");
    await first(".display-form").waitFor();
    assert.deepEqual(
      await measure(".platforms-grid"),
      base,
      "display shifted background",
    );
    await click(".display-form footer button");
    await first("#reader-tools").waitFor();
    await page.keyboard.press("Escape");
    await menu("板块排序");
    await first(".board-sort").waitFor();
    await page.keyboard.press("Escape");
    await first(".board-sort").waitFor({ state: "detached" });
    assert.deepEqual(await measure(".platforms-grid"), base, "settings return");
    if (m) await menu("今日要闻");
    else await click(".brand-row .news-link");
    await click(".reader-news article footer button");
    await first(".news-copy").waitFor();
    await settle();
    await page.evaluate(() => window.scrollTo(0, 300));
    await click(".brand-row .press-link");
    await first(".read-title").waitFor();
    await back(".news-copy");
    assert.equal(await page.evaluate(() => window.scrollY), 300, "news return");
    await click(".reader-news header button");
    await list.waitFor();
    assert.deepEqual(
      await measure(".platforms-grid"),
      base,
      "news return to feed",
    );
    await click(".brand-row .press-link");
    await click(".read .issue-actions .primary");
    await click(".mail section > button.red");
    await click(".story button.muted");
    await click(".read-title button");
    await list.waitFor();
    assert.deepEqual(
      await measure(".platforms-grid"),
      base,
      "mail return loop",
    );
    assert.deepEqual(errors, []);
    console.log("PASS motion", m ? "mobile" : "desktop", {
      rankTop,
      detailTop,
      scroll: base[4],
      calendar,
      search,
    });
  } finally {
    await browser.close();
  }
}
Promise.all([
  check(false).catch((e) => {
    console.error("desk", e);
    process.exitCode = 1;
  }),
  check(true),
]).catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
