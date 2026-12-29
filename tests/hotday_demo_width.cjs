// Run against a locally rendered snapshot or https://demo.hotday.uk/.
// Do not let headless Chromium's default hidden scrollbars mask layout shifts.
const assert = require("node:assert/strict");
const { chromium, webkit } = require("playwright");

const panels = [
  "显示设置",
  "板块排序",
  "日历与黄历",
  "RSS 订阅",
  "音乐播放器",
  "管理关注",
];
async function check(engine, widths) {
  const mobile = engine === webkit;
  const browser = await engine.launch(
    mobile
      ? { executablePath: process.env.WEBKIT_PATH }
      : {
          ignoreDefaultArgs: ["--hide-scrollbars"],
          args: ["--disable-features=OverlayScrollbar"],
        },
  );
  try {
    const page = await browser.newPage({
      isMobile: mobile,
      hasTouch: mobile,
      viewport: { width: widths[0], height: 844 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route(/\/(music|yellowCalendar)$/, (r) =>
      r.fulfill({
        json: { code: 200, data: [] },
        headers: { "access-control-allow-origin": "*" },
      }),
    );
    await page.route("**://oss.datehoer.com/**", (r) => r.abort());
    await page.goto(process.argv[2], {
      waitUntil: "domcontentloaded",
      timeout: 60000,
    });
    await page.locator(".rank-column").nth(6).waitFor({ timeout: 60000 });
    await page.evaluate(() => document.fonts.ready);
    const measure = () =>
      page.evaluate(() => {
        const boxes = [
          ".brand-row",
          ".categories",
          ".issue-strip",
          ".platforms-grid",
          ".rank-column ol",
          ".options",
        ].map((s) => {
          const { x, y, width } = document
            .querySelector(s)
            .getBoundingClientRect();
          return [s, x, y, width];
        });
        return { boxes, y: window.scrollY };
      });
    for (const width of widths) {
      await page.setViewportSize({ width, height: 844 });
      await page.evaluate(() => window.scrollTo(0, 0));
      const gutter = await page.evaluate(
        () => window.innerWidth - document.body.getBoundingClientRect().width,
      );
      const before = await measure();
      const header = await page.locator(".brand-row").evaluate((row) => {
        const center = (selector) => {
          const r = row.querySelector(selector).getBoundingClientRect();
          return r.y + r.height / 2;
        };
        const nav = row.querySelector(".header-flow");
        return {
          wordmark: row.querySelector("h1").innerText.trim(),
          centers: ["h1", ".categories", ".reader-actions", ".options"].map(
            center,
          ),
          overflow: nav.scrollWidth - nav.clientWidth,
          height: row.clientHeight,
        };
      });
      assert.equal(header.wordmark, "HotDay.");
      assert(Math.max(...header.centers) - Math.min(...header.centers) < 2);
      assert(header.height < 100);
      if (width >= 761)
        assert(header.overflow <= 1, "desktop actions are offscreen " + width);
      const footer = await page.locator(".edition-end").evaluate((el) => {
        const buttons = [...el.querySelectorAll("nav button, nav a")];
        return {
          rows: new Set(buttons.map((b) => b.offsetTop)).size,
          clipped: el.scrollWidth > el.clientWidth,
        };
      });
      assert.deepEqual(footer, { rows: 1, clipped: false });

      for (const [i, label] of panels.entries()) {
        await page.locator(".brand-row .options").click();
        await page
          .locator(".tools-main button")
          .filter({ hasText: label })
          .click();
        const panel = page.locator("dialog[open]");
        await panel.waitFor();
        assert(
          await panel.evaluate((el) => el.scrollWidth <= el.clientWidth),
          width + " " + label + " horizontal overflow",
        );
        assert.deepEqual(
          await measure(),
          before,
          width + " " + label + " open",
        );
        if (i % 3 === 0) await panel.locator("header button").first().click();
        else if (i % 3 === 1) await page.keyboard.press("Escape");
        else await page.mouse.click(3, 3);
        await panel.waitFor({ state: "detached" });
        assert.deepEqual(
          await measure(),
          before,
          width + " " + label + " closed",
        );
      }
      console.log(
        "PASS",
        engine.name(),
        width,
        "gutter",
        gutter,
        "header",
        before.boxes[0][3],
        "six panels",
      );
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
(async () => {
  await check(chromium, [887, 1440, 795, 761, 1874]);
  await check(webkit, [390, 320]);
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
