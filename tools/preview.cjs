// Same checks as the frozen web task, now against the actual handbook on disk.
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const pw = require(process.env.STUDY_PLAYWRIGHT || "playwright");
const site = pathToFileURL(path.resolve(__dirname, "../site/index.html")).href;

module.exports = async function preview(script, test, engine = "chromium") {
  assert.equal(path.resolve(script), path.resolve(__dirname, "../site/app.js"));
  const browser = await pw[engine].launch({ headless: true });
  const errors = [];
  try {
    const page = await browser.newPage({ serviceWorkers: "block", acceptDownloads: false });
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (r) => {
      if (!r.url().startsWith("file:")) errors.push("Unexpected external resource");
    });
    await page.route(/^https?:/, (r) => r.abort());
    page.setDefaultTimeout(4200);
    const go = async (hash) => {
      await page.goto(site + hash);
      await page.evaluate(() => document.fonts.ready);
    };
    await test(page, go);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
};
