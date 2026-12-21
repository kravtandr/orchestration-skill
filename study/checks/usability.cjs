// Exploratory checks on the nine already delivered applications. No live hosts.
"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { chromium } = require(process.env.STUDY_PLAYWRIGHT || "playwright");
const bounds = process.argv.includes("--bounds");
const axe = bounds ? null : process.env.STUDY_AXE || require.resolve("axe-core/axe.min.js");
const root = path.resolve(__dirname, "..");
const output = path.join(root, bounds ? "layout.json" : "usability.json");
const check = process.argv.includes("--check");
const screenshots = path.join(root, "../reports/screens");
const base = "https://local.invalid/";
const files = {
  "index.html": "text/html",
  "styles.css": "text/css",
  "model.js": "application/javascript",
  "app.js": "application/javascript",
};
const cases = {
  "inbox-astra": "inbox/a",
  "inbox-kimi": "inbox/c",
  "inbox-composer": "inbox/d",
  "inbox-local": "inbox/b",
  "solo2-astra": "solo2/a",
  "solo3-astra": "solo3/a",
  team: "team/app",
  team2: "team2/app",
  team3: "team3/app",
};
const body = [
  { id: "API-17", rev: 3, ts: 1797808450, level: 1, title: "Задержка ответов на запросы" },
  { id: "LOG-02", rev: 2, ts: 1797808760, level: 3, title: "Архив журнала подготовлен" },
  { id: "JOB-21", rev: 5, ts: 1797808730, level: 2, title: "Повторная обработка очереди" },
]
  .map((x) => JSON.stringify(x))
  .join("\n");

// A page can fit the viewport even though a label visibly crosses its card border.
// Run separately so the original accessibility observations stay immutable.
function panelBounds() {
  const crossing = [];
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = texts.nextNode(); node; node = texts.nextNode()) {
    if (
      !node.textContent.trim() ||
      node.parentElement.closest("textarea, option, script, style, [hidden], select, svg")
    )
      continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0 && r.height > 0);
    if (!rects.length) continue;
    const right = Math.max(...rects.map((r) => r.right));
    const left = Math.min(...rects.map((r) => r.left));
    for (let el = node.parentElement; el; el = el.parentElement) {
      const box = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      if (
        style.display === "inline" ||
        !box.width ||
        !parseFloat(style.borderLeftWidth) ||
        !parseFloat(style.borderRightWidth)
      )
        continue;
      const distance = Math.max(box.left - left, right - box.right);
      if (distance > 1) {
        crossing.push({
          text: node.textContent.trim().slice(0, 60),
          panel: el.className,
          side: right > box.right ? "right" : "left",
          cssPixels: Math.round(distance * 10) / 10,
        });
      }
      break;
    }
  }
  return { documentWidth: document.documentElement.scrollWidth, crossing };
}

async function inspect(browser, name, folder, width) {
  const context = await browser.newContext({
    serviceWorkers: "block",
    acceptDownloads: false,
    viewport: { width, height: width === 360 ? 780 : 920 },
    timezoneId: "UTC",
    locale: "ru-RU",
    reducedMotion: "reduce",
  });
  const errors = [];
  try {
    await context.route("**/*", (r) => {
      const url = r.request().url(),
        key = url.slice(base.length);
      if (!url.startsWith(base) || !Object.hasOwn(files, key)) {
        if (!url.endsWith("favicon.ico")) errors.push("External request");
        return r.abort();
      }
      return r.fulfill({
        body: fs.readFileSync(path.join(root, "submissions", folder, key)),
        contentType: files[key] + ";charset=utf-8",
        headers: {
          "content-security-policy":
            "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src data:",
        },
      });
    });
    const p = await context.newPage();
    p.setDefaultTimeout(3500);
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(base + "index.html");
    await p.locator("#draft").fill(body);
    await p.click("#apply");
    const get = (id) => p.locator('[data-id="' + id + '"] [data-action="ack"]');
    await get("API-17").waitFor({ state: "visible" });
    await p.evaluate(async () => {
      await document.fonts.ready;
      window.scrollTo(0, 0);
    });
    if (bounds) {
      const layout = await p.evaluate(panelBounds);
      assert.deepEqual(errors, []);
      return layout;
    }
    if (!check && name.startsWith("inbox-")) {
      fs.mkdirSync(screenshots, { recursive: true });
      await p.screenshot({
        path: path.join(screenshots, name + "-" + width + ".png"),
        fullPage: true,
        animations: "disabled",
      });
    }
    await p.addScriptTag({ path: axe });
    if (check)
      p.on("console", (m) => {
        if (m.text().startsWith("axe: ")) console.log(name, width, m.text());
      });
    const metrics = await p.evaluate(async () => {
      const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];
      const scan = await axe.run(document, { runOnly: { type: "tag", values: tags } });
      for (const failure of scan.violations)
        console.log(
          "axe: " +
            failure.id +
            " " +
            failure.nodes[0].target.join(" ") +
            " " +
            failure.nodes[0].failureSummary,
        );
      const rules = Object.fromEntries(scan.violations.map((r) => [r.id, r.nodes.length]));
      const overflow = document.documentElement.scrollWidth > innerWidth;
      return { version: axe.version, rules, overflow };
    });
    const active = () =>
      p.evaluate(
        () =>
          document.activeElement.closest("[data-id]")?.dataset.id ||
          document.activeElement.id ||
          document.activeElement.tagName,
      );
    await get("API-17").press("Enter");
    await p.waitForFunction(
      () =>
        document.querySelector('[data-id="API-17"] [data-action="ack"]')?.getAttribute("aria-pressed") ===
        "true",
    );
    const after = await active();
    await p.keyboard.press("Tab");
    const next = await active();
    assert.deepEqual(errors, []);
    return { ...metrics, focusKept: after === "API-17", tabNext: next === "JOB-21" };
  } finally {
    await context.close();
  }
}

async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const records = {};
    for (const [name, folder] of Object.entries(cases)) {
      records[name] = {};
      for (const w of [1280, 360]) records[name][w] = await inspect(browser, name, folder, w);
      console.log(name, JSON.stringify(records[name]));
    }
    const data = { engine: "Chromium", version: browser.version(), records };
    if (check) assert.deepEqual(data, JSON.parse(fs.readFileSync(output, "utf8")));
    else fs.writeFileSync(output, JSON.stringify(data, null, 2) + "\n", { flag: "wx" });
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
