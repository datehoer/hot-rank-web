// Verify the demo without submitting anything or fetching any audio.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
async function run() {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 960 },
      reducedMotion: "reduce",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(() => {
      // Keep copy-button checks separate from the user's system clipboard.
      Object.defineProperty(navigator, "clipboard", {
        value: {
          async writeText(url) {
            if (window.blockCopy) throw new Error("Copy unavailable");
            window.copiedFeed = url;
          },
        },
      });
      // Simulate transport events. No media URL is handed to a real player.
      const sources = new WeakMap(),
        running = new WeakSet();
      Object.defineProperties(HTMLMediaElement.prototype, {
        src: {
          get() {
            return sources.get(this) || "";
          },
          set(s) {
            sources.set(this, s);
          },
        },
        paused: {
          get() {
            return !running.has(this);
          },
        },
        play: {
          value() {
            this.rejectPlay?.();
            running.add(this);
            return new Promise((resolve, reject) => {
              this.addEventListener("playing", resolve, { once: true });
              this.rejectPlay = () => {
                this.removeEventListener("playing", resolve);
                running.delete(this);
                reject(new Error("Playback interrupted"));
              };
            });
          },
        },
        pause: {
          value() {
            this.rejectPlay?.();
            running.delete(this);
            this.dispatchEvent(new Event("pause"));
          },
        },
      });
    });
    await page.route("**/music", async (r) => {
      await r.fulfill({
        json: {
          code: 200,
          data: [1, 2, 3].map((id) => ({
            title: "QA " + id,
            id,
            url: "https://oss.datehoer.com/test-" + id,
          })),
        },
        headers: { "access-control-allow-origin": "*" },
      });
    });
    await page.route("**/yellowCalendar", (r) =>
      r.fulfill({
        json: {
          code: 200,
          data: {
            gregorian_calendar: "2026年12月24日",
            lunar_calendar: "冬月十六",
            good_actions: ["阅读"],
            bad_actions: [],
          },
        },
        headers: { "access-control-allow-origin": "*" },
      }),
    );
    await page.goto(process.argv[2], { waitUntil: "domcontentloaded" });
    await page.locator(".rank-column").nth(6).waitFor();
    const menu = async (label) => {
      await page.locator(".brand-row .options").click();
      await page
        .locator(".tools-main button")
        .filter({ hasText: label })
        .click();
    };
    const close = async () => {
      await page.keyboard.press("Escape");
      await page.locator("dialog[open]").waitFor({ state: "hidden" });
    };
    await menu("音乐播放器");
    const player = page.locator("audio");
    const play = page.locator(".track .play");
    const spinners = page.locator(".music-body .busy-wheel");
    const checkLoading = async (title) => {
      assert.equal(await spinners.count(), 2);
      assert(await play.locator(".busy-wheel").isVisible());
      const row = page.locator('.playlist button[aria-busy="true"]');
      assert.equal(await row.locator("strong").innerText(), title);
      assert(await row.locator(".busy-wheel").isVisible());
    };
    await play.click();
    await checkLoading("QA 1");
    await player.dispatchEvent("playing");
    await page.locator('button[aria-label="暂停"]').waitFor();
    assert.equal(await spinners.count(), 0);
    await player.dispatchEvent("waiting");
    await checkLoading("QA 1");
    await page.locator('button[aria-label="下一首"]').click();
    assert.equal(await page.locator(".track b").innerText(), "QA 2");
    await checkLoading("QA 2");
    await page.locator('button[aria-label="上一首"]').click();
    assert.equal(await page.locator(".track b").innerText(), "QA 1");
    await checkLoading("QA 1");
    await player.evaluate((el) => el.rejectPlay());
    await page.locator(".track .failure").waitFor();
    assert.equal(await spinners.count(), 0);
    await play.click();
    await checkLoading("QA 1");
    await player.dispatchEvent("playing");
    await page.locator('button[aria-label="暂停"]').click();
    await page.locator('button[aria-label="播放"]').waitFor();
    await page.locator(".playlist button").nth(2).click();
    await checkLoading("QA 3");
    await play.click();
    assert.equal(await spinners.count(), 0);
    assert(await page.locator(".track .failure").isHidden());
    await page.locator(".controls input").fill("25");
    assert.equal(await page.locator("audio").evaluate((a) => a.volume), 0.25);
    await close();
    await menu("板块排序");
    const rows = page.locator(".board-sort li");
    const second = await rows.nth(1).getAttribute("data-name");
    const third = await rows.nth(2).getAttribute("data-name");
    await rows.nth(1).locator(".handle").dragTo(rows.nth(3));
    assert.equal(await rows.nth(3).getAttribute("data-name"), second);
    await page.locator(".board-sort footer button").first().click();
    assert.equal(await rows.nth(1).getAttribute("data-name"), second);
    await rows.nth(1).locator("button").first().click();
    const visibility = rows.nth(2).locator("button").last();
    await visibility.click();
    assert.equal(await visibility.getAttribute("aria-label"), "显示" + third);
    await visibility.click();
    assert.equal(await visibility.getAttribute("aria-label"), "隐藏" + third);
    await visibility.click();
    await page.locator(".board-sort footer button").last().click();
    assert(
      !(await page.locator(".rank-column h2").allInnerTexts()).includes(third),
    );
    assert.equal(
      (await page.locator(".rank-column h2").first().innerText()).trim(),
      second,
    );
    await menu("日历与黄历");
    await page.locator(".lunar").waitFor();
    const name = page.locator(".month h3");
    const month = await name.innerText();
    const today = page.locator(".almanac .date button");
    assert(await today.isHidden());
    await page.locator(".month .next").click();
    assert.notEqual(month, await name.innerText());
    await today.click();
    assert.equal(month, await name.innerText());
    assert(await today.isHidden());
    await close();
    await menu("RSS 订阅");
    assert.deepEqual(
      await page
        .locator(".rss-tool a")
        .evaluateAll((a) => a.map((x) => x.href).sort()),
      ["https://www.hotday.uk/feed", "https://www.hotday.uk/feed_with_ai"],
    );
    for (const feed of await page.locator(".rss-tool section").all()) {
      await feed.locator("button").click();
      await feed.locator("button.copied").waitFor();
      assert.equal(
        await page.evaluate(() => window.copiedFeed),
        await feed.locator("a").getAttribute("href"),
      );
    }
    await page.evaluate(() => (window.blockCopy = true));
    await page.locator(".rss-tool section button").first().click();
    await page.locator(".rss-tool [role=alert]").waitFor();
    await close();
    await menu("显示设置");
    assert.equal(
      await page.locator(".auto-columns").getAttribute("aria-pressed"),
      "true",
    );
    await page.locator(".columns button").nth(1).click();
    await page.locator(".display-form .save").click();
    assert.equal(
      await page
        .locator(".platforms-grid")
        .evaluate(
          (el) => getComputedStyle(el).gridTemplateColumns.split(" ").length,
        ),
      2,
    );
    await menu("切换到英文");
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator("html[lang=en] .rank-column").nth(6).waitFor();
    assert.equal(
      (await page.locator(".rank-column h2").first().innerText()).trim(),
      second,
    );
    await menu("Switch to Chinese");
    await page.locator("html[lang=zh-CN]").waitFor();
    await menu("显示设置");
    await page.locator(".auto-columns").click();
    await page.locator(".display-form .save").click();
    assert.equal(await page.locator(".custom-columns").count(), 0);
    assert.deepEqual(errors, []);
    console.log("PASS tools, order, preferences and simulated transport");
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
