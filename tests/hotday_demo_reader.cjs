// Run against the demo with Playwright. Optional output folder for reader screenshots.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const [base, out] = process.argv.slice(2);
const states = [
  "home",
  "board",
  "following",
  "tech",
  "news",
  "expanded",
  "dark",
  "english",
  "loading",
  "failed",
  "empty",
  "archive",
  "dismissed",
  "tools",
  "scrolled",
  "full",
  "feedback",
];
async function run(m) {
  const b = m
    ? await webkit.launch({ executablePath: process.env.WEBKIT_PATH })
    : await chromium.launch();
  try {
    const p = await b.newPage({
      viewport: m ? { width: 390, height: 844 } : { width: 1440, height: 1024 },
      hasTouch: m,
      isMobile: m,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    p.setDefaultTimeout(13000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    const l = (s) => p.locator(s).first();
    const click = (s) => l(s).click();
    const tab = (i) => p.locator(".categories > button").nth(i).click();
    const menu = async (t) => {
      await click(".options");
      await p
        .locator("#reader-tools button")
        .filter({ hasText: t })
        .first()
        .click();
    };
    const seen = new Set();
    async function shot(i) {
      await p.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        );
      });
      assert(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
        "overflow " + states[i] + (m ? "-mobile" : "-desktop"),
      );
      if (out)
        await p.screenshot({
          path: path.join(
            out,
            states[i] + (m ? "-mobile" : "-desktop") + ".png",
          ),
        });
      seen.add(i);
    }
    const boards = [
      "B站热榜",
      "少数派",
      "澎湃新闻",
      "抖音",
      "金十",
      "掘金",
    ].map((name) => ({
      name,
      data: Array.from({ length: 40 }, (_, i) => ({
        hot_label: name + " " + (i + 1),
        hot_url: "https://example.org/" + i,
        hot_value: 0,
      })),
    }));
    const data = (json) => (route) =>
      route.fulfill({ json, headers: { "access-control-allow-origin": "*" } });
    await p.route(
      "**/feed/ranks.json",
      data({ boards, fetchedAt: Date.now() }),
    );
    await p.route("**/rank/hot*", data({ code: 200, data: boards }));
    await p.route(
      "**/todayTopNews",
      data({
        code: 200,
        data: [
          {
            hot_label: "要闻",
            hot_content: "摘要",
            content: "详情",
            hot_value: 0,
            hot_tag: "资讯",
            hot_url: "https://example.org/",
          },
        ],
      }),
    );
    await p.goto(base + "#classic");
    await p.waitForURL("**/#live");
    await p
      .locator(".rank-column")
      .first()
      .getByText("B站热榜 1", { exact: true })
      .waitFor();
    await shot(0);
    await click(".rank-column h2 button");
    await l(".board-detail").waitFor();
    await shot(1);
    await click(".board-detail .follow");
    await click(".board-detail .follow");
    await click(".board-detail .back");
    await tab(1);
    await click(".feed-status.following button");
    for (let i of m ? [1, 4] : [1, 4, 0])
      await p.locator(".choices button").nth(i).click();
    await p.keyboard.press("Escape");
    await l(".category-end").waitFor();
    await shot(2);
    await tab(3);
    await shot(3);
    await click(".category-end button");
    assert.equal(
      await p.locator(".categories [aria-pressed=true]").innerText(),
      "全部",
    );
    assert.equal(await p.locator(".rank-column").count(), 6);
    if (m) await menu("今日要闻");
    else
      await p
        .locator(".brand-row button")
        .filter({ hasText: "今日要闻" })
        .click();
    await l(".reader-news article").waitFor();
    await shot(4);
    await click(".reader-news footer button");
    await shot(5);
    await click(".reader-news footer button");
    await p.locator(".news-copy").waitFor({ state: "detached" });
    assert.equal(await p.locator(".news-copy").count(), 0);
    await click(".reader-news header button");
    await l(".platforms-grid").waitFor();
    assert.equal(
      await p.locator(".categories [aria-pressed=true]").innerText(),
      "全部",
    );
    await menu("深色模式");
    await shot(6);
    await menu("深色模式");
    await menu("切换到英文");
    await shot(7);
    await menu("Switch to Chinese");
    await tab(4);
    await l(".feed-status.empty").waitFor();
    await shot(10);
    await click(".feed-status button");
    await p.goto(base + "#sample");
    await l(".issue-strip").waitFor();
    await shot(11);
    await click(".dismiss");
    await shot(12);
    await p.reload();
    await l(".rank-column").waitFor();
    assert.equal(await p.locator(".issue-strip").count(), 0);
    await click(".options");
    await shot(13);
    await p.getByRole("button", { name: "显示往期选读" }).click();
    await l(".issue-strip").waitFor();
    const ol = l(".rank-column ol");
    await ol.evaluate((el) => (el.scrollTop = el.scrollHeight));
    await ol.locator("li").nth(16).waitFor();
    await ol.evaluate((el, step) => (el.scrollTop = 16 * step), m ? 44 : 39);
    await p.getByText("回到榜首", { exact: true }).first().waitFor();
    await shot(14);
    await click(".rank-column footer .all-link");
    await p.waitForFunction(
      () => document.querySelector(".rank-column ol").scrollTop === 0,
    );
    await click(".rank-column footer .all-link");
    await l(".board-detail").waitFor();
    await shot(15);
    await p.goBack();
    await l(".issue-strip").waitFor();
    await tab(6);
    const feedback = l(".edition-end nav a");
    await feedback.scrollIntoViewIfNeeded();
    assert.equal(
      await feedback.getAttribute("href"),
      "https://github.com/datehoer/hot-rank-web/issues",
    );
    await shot(16);
    await p.evaluate(() => {
      sessionStorage.clear();
      localStorage.clear();
    });
    let release;
    const delay = new Promise((r) => (release = r));
    let retry = false;
    await p.route(
      (u) => u.pathname === "/",
      async (route) => {
        const response = await route.fetch();
        const body = (await response.text()).replace(
          /<script id="initial-boards"[^>]*>.*?<\/script>/s,
          "",
        );
        await route.fulfill({ response, body });
      },
    );
    await p.route("**/rank/hot*", async (route) => {
      await delay;
      await route.fulfill({
        json: retry
          ? {
              code: 200,
              data: [
                {
                  name: "Test",
                  data: [{ hot_label: "Test", hot_url: "https://example.org" }],
                },
              ],
            }
          : { code: 503, data: [] },
      });
    });
    await p.goto(base + "?noSnapshot=1#live");
    await l(".feed-status.loading").waitFor();
    await shot(8);
    release();
    await l(".feed-status.failed").waitFor();
    await shot(9);
    retry = true;
    await click(".feed-status button");
    await l(".rank-column").waitFor();
    assert.deepEqual(errors, []);
    assert.equal(seen.size, 17);
    console.log(
      "PASS",
      m ? "WebKit mobile" : "Chromium desktop",
      seen.size,
      "states, back, retry and preferences",
    );
  } finally {
    await b.close();
  }
}
Promise.all([run(false), run(true)]).catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
