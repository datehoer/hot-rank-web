'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
const compose = require('./compose.cjs');

async function print(issue, folder) {
  // A real document URL lets Chromium export named, in-PDF destinations.
  const html = path.join(folder, 'print.html');
  const css = fs.readFileSync(path.join(__dirname, 'print.css'), 'utf8');
  fs.writeFileSync(html, `<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy"
          content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
    <style>${css}</style><body><main></main></body></html>`);
  const browser = await chromium.launch({
    executablePath: process.env.PRESS_CHROMIUM || undefined,
    args: ['--disable-background-networking'],
  });
  try {
    const page = await browser.newPage({offline: true, serviceWorkers: 'block'});
    const file = pathToFileURL(html).href;
    await page.route('**/*', route => route.request().url() === file ? route.continue() : route.abort());
    await page.emulateMedia({media: 'print'});
    await page.goto(file);
    const report = await page.evaluate(compose, issue);
    await page.pdf({path: path.join(folder, 'raw.pdf'), preferCSSPageSize: true, printBackground: true});
    process.stdout.write(JSON.stringify(report));
  } finally {
    await browser.close();
  }
}

print(JSON.parse(fs.readFileSync(0, 'utf8')), process.argv[2]).catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
