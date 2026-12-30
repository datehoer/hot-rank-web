// Run with Playwright. Pass a local preview build directory or a demo URL, then optionally a screenshot directory.
// With the subscription feature off, even the new URLs must stay read-only.
// No API requests, enrollment UI, or simulated success screens may appear.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const target = process.argv[2] || "vue-ui/dist-review";
const output = process.argv[3];
const local = !/^https?:/.test(target);
const base = local ? "http://press.test/" : target.split("#")[0];
const screens = ["read", "story", "mail"];

async function test(browser, width, height, en = false) {
  const page = await browser.newPage({
    viewport: { width, height },
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  const errors = [];
  const measurements = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.setDefaultTimeout(local ? 8000 : 45000);
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/press/"))
      errors.push("Unexpected press API call on a read-only build");
    if (request.method() !== "GET" && request.resourceType() !== "ping") {
      if (!url.pathname.startsWith("/cdn-cgi/"))
        errors.push("Unexpected transmission: " + url.pathname);
      return route.abort();
    }
    if (
      url.origin !== new URL(base).origin ||
      url.pathname.startsWith("/cdn-cgi/")
    )
      return route.abort();
    if (!local) return route.continue();
    if (
      url.pathname !== "/" &&
      !url.pathname.startsWith("/assets/") &&
      !url.pathname.startsWith("/sample/")
    )
      return route.abort();
    const filename = path.join(
      target,
      url.pathname === "/" ? "index.html" : url.pathname,
    );
    return route.fulfill({ path: filename });
  });
  if (en)
    await page.addInitScript(() =>
      localStorage.setItem("hotday-review-locale", "en"),
    );
  const press = page.locator(".press-view");
  const click = async (s) => press.locator(s).click();
  async function check(view, save = true) {
    await page.locator('.press-view[data-page="' + view + '"]').waitFor();
    if (view === "mail") {
      const iframe = press.locator("iframe[data-ready=true]");
      await iframe.waitFor();
      const report = await iframe.evaluate((el) => {
        const doc = el.contentDocument;
        return {
          stories: doc.querySelectorAll("h1,h3").length,
          images: [...doc.images].filter((i) => i.complete && i.naturalWidth)
            .length,
          overflow: doc.documentElement.scrollWidth > el.clientWidth + 1,
          nested: doc.documentElement.scrollHeight > el.clientHeight + 1,
          internal: /制作耗时|模型费用|内部试读版/.test(doc.body.textContent),
        };
      });
      assert.deepEqual(report, {
        stories: 32,
        images: 2,
        overflow: false,
        nested: false,
        internal: false,
      });
    }
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(
        Array.from(document.querySelectorAll(".press-view img")).map((img) =>
          img.decode(),
        ),
      );
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      );
    });
    const info = await press.evaluate((el) => {
      const list = (sel) =>
        Array.from(el.querySelectorAll(sel)).filter(
          (x) => x.getClientRects().length,
        );
      const rect = (x) => {
        let r = x.getBoundingClientRect();
        return [r.x, r.y, r.width, r.height];
      };
      const boxes = list("img").map((img) => ({
        icon: img.src.split("/").pop(),
        size: rect(img),
        valid: img.src.endsWith(".svg")
          ? img.naturalWidth === img.width && img.naturalHeight === img.height
          : img.naturalWidth > 0 &&
            Math.abs(
              img.width / img.height - img.naturalWidth / img.naturalHeight,
            ) < 0.01,
      }));
      const clipped = list(
        "button, input, textarea, p, h1, h2, .mail, .feature, .issue-actions",
      )
        .filter(
          (x) =>
            x.getBoundingClientRect().right > innerWidth + 1 ||
            x.getBoundingClientRect().left < -1,
        )
        .map((x) => x.className || x.tagName);
      return {
        width: document.documentElement.scrollWidth,
        boxes,
        clipped,
        heading: list("h1,h2").map(rect),
        actions: list(".primary").map(rect),
      };
    });
    assert(info.width <= width, view + " overflows " + width);
    assert.deepEqual(info.clipped, [], view + " clipped at " + width);
    assert(
      info.boxes.every((b) => b.valid),
      JSON.stringify(info.boxes),
    );
    if (en)
      assert(
        !/[\u4e00-\u9fff]/.test(await press.innerText()),
        "Untranslated copy " + view,
      );
    if (!save) return;
    const name = view + "-" + width;
    measurements.push({ name, view, ...info });
    if (output && !en) {
      await page.mouse.move(1, 1);
      await page.screenshot({
        path: path.join(output, name + ".png"),
        animations: "disabled",
      });
    }
  }
  try {
    await page.addInitScript(() =>
      localStorage.setItem("hotday-review-subscribed-demo", "true"),
    );
    await page.goto(base + "#sample/read");
    await check("read");
    await page.waitForURL("**/#live/read");
    assert.equal(await press.locator("form,input,textarea").count(), 0);
    assert.equal(await press.locator("li a[target=_blank]").count(), 5);
    await click(".read button:visible.red");
    await check("story");
    await click(".story button.muted");
    await check("read", false);
    await click(".read .issue-actions .primary");
    await check("mail");
    const mailY = await page.evaluate(() => {
      window.scrollTo(0, document.documentElement.scrollHeight);
      return scrollY;
    });
    await click(".mail section > button.red");
    await check("story", false);
    await page.goBack();
    await check("mail", false);
    assert(
      Math.abs((await page.evaluate(() => scrollY)) - mailY) < 2,
      "Mail scroll did not restore",
    );
    await page.evaluate(() => window.scrollTo(0, 0));
    await click(".mail header button");
    await check("read", false);
    for (const pageName of [
      "contact",
      "subscribe",
      "manage",
      "manage/sample",
      "confirm/sample",
      "unsubscribe/sample",
      "feedback/sample/3",
      "archive",
      "issue/1",
      "verify",
      "pending",
      "unsubscribe",
      "unsubscribed",
      "sent",
      "success",
    ]) {
      await page.evaluate((name) => {
        location.hash = "live/" + name;
      }, pageName);
      await page.waitForFunction(() => location.hash === "#live");
      assert.equal(
        await page.locator(".press-view, .subscribed-strip").count(),
        0,
      );
      assert.doesNotMatch(
        await page.locator("body").innerText(),
        /reader@example|订阅成功|留言已收到|Message received/,
      );
    }
    assert.deepEqual(
      measurements.map((m) => m.view),
      screens,
    );
    assert.deepEqual(errors, []);
    if (output)
      fs.writeFileSync(
        path.join(output, "geometry-" + width + (en ? "-en" : "") + ".json"),
        JSON.stringify(measurements, null, 2),
      );
    console.log(
      "PASS",
      width,
      height,
      en ? "en" : "zh-CN",
      measurements.length,
    );
  } finally {
    await page.close();
  }
}
(async () => {
  if (output) fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch();
  try {
    for (const [w, h, english] of [
      [1440, 1024, false],
      [390, 844, false],
      [1440, 1024, true],
      [390, 844, true],
      [320, 640, true],
    ])
      await test(browser, w, h, english);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
