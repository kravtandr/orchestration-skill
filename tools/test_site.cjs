const assert = require("node:assert/strict");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const preview = require("./preview.cjs");
const app = path.resolve(__dirname, "../site/app.js");
const widths = [320, 360, 390, 520, 680, 768, 831, 895, 940, 1024, 1080, 1161, 1280, 1440];

async function orcaGuide(page, go) {
  const scenes = {
    current: ["workspace", "current", "status", "session", "worker", "coordinator"],
    child: ["child", "branch", "cleanup"],
    ask: ["ask", "reply"],
  };
  const part = (key) => page.locator(`.orca-part[href="#orca/${key}"]`);
  async function selected(key) {
    await page.waitForSelector(`.orca-part[aria-current][href="#orca/${key}"]`);
    assert.equal(await page.locator(".orca-part[aria-current]").count(), 1);
    const title = await page.locator(".orca-detail h2").innerText();
    assert.ok(title && (await part(key).getAttribute("aria-label")).endsWith(title));
    assert.equal(await page.locator("nav [aria-current]").getAttribute("href"), "#orca");
    assert.equal(await page.locator(".orca-tabs [aria-current]").count(), 1);
  }

  await go("#overview/workers");
  await page.click('.inspector a[href="#orca/worker"]');
  await selected("worker");
  assert.match(await page.locator(".orca-detail").innerText(), /Task ID и Dispatch ID/);
  assert.deepEqual(await page.locator(".orca-roles .orca-arrows span").allTextContents(), [
    "Задание",
    "Отчёт",
  ]);
  await page.click('nav a[href="#orca"]');
  await selected("current");
  assert.equal(await page.locator(".orca-logos svg[role=img]").count(), 4);
  assert.equal(await page.locator(".orca-chat").count(), 4);
  assert.equal(await page.locator(".orca-legend li").count(), 4);
  // Each compact icon and its full chat row link to the same explanation.
  const shortcuts = page.locator(".orca-shortcut");
  const rows = page.locator(".orca-chat");
  const iconY = () => page.locator(".orca-strip").evaluate((el) => el.getBoundingClientRect().top + scrollY);
  const initialY = await iconY();
  for (let i = 0; i < 4; i++) {
    const shortcut = shortcuts.nth(i);
    const row = rows.nth(i);
    assert.equal(await shortcut.getAttribute("href"), await row.getAttribute("href"));
    if (i === 0) await shortcut.press("Enter");
    else await shortcut.click();
    await selected(["status", "session", "worker", "coordinator"][i]);
    assert.ok(Math.abs((await iconY()) - initialY) < 1, "Changing a chat moved the icon strip");
    assert.ok(await shortcut.evaluate((el) => el.matches("[data-selected]:focus")));
    assert.equal(await row.getAttribute("aria-current"), "true");
  }
  await part("current").click();
  await selected("current");
  assert.equal(await page.locator(".orca-shortcut[data-selected]").count(), 0);
  await part("status").press("Enter");
  await selected("status");
  await page.keyboard.press("ArrowRight");
  await selected("session");
  await page.goBack();
  await selected("status");
  await page.goForward();
  await selected("session");
  await page.reload();
  await selected("session");
  await page.locator(".orca-pager a").first().click();
  await selected("status");
  await page.click("#theme");
  for (const [scene, keys] of Object.entries(scenes)) {
    const mode = page.locator(`.orca-tabs a[href="#orca/${scene}"]`);
    await mode.press("Enter");
    assert.equal(await mode.getAttribute("aria-current"), "location");
    assert.ok(await mode.evaluate((el) => el === document.activeElement));
    assert.equal(await page.locator(".orca-part").count(), keys.length);
    for (const key of keys) {
      await part(key).click();
      await selected(key);
      assert.equal(await page.evaluate(() => location.hash), "#orca/" + key);
      for (const width of [...widths, 375, 416, 521, 620, 621, 941, 1160]) {
        await page.setViewportSize({ width, height: 760 });
        const bad = await page.evaluate(() => {
          const selectors =
            "html,.bar,nav,nav a,.orca-tabs a,.orca-board,.orca-strip,.orca-part,.orca-detail,.orca-roles,.orca-rules,.orca-legend li";
          return [...document.querySelectorAll(selectors)]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.className || el.tagName);
        });
        assert.deepEqual(bad, [], key + " at " + width + "px: " + bad);
      }
    }
  }
  await page.setViewportSize({ width: 320, height: 680 });
  await go("#orca");
  await page.click(".orca-badged");
  await selected("status");
  const visible = await page.evaluate(() => {
    const row = document.querySelector(".orca-part[aria-current]").getBoundingClientRect();
    return (
      row.top >= 0 && document.querySelector("#orca-description").getBoundingClientRect().top < innerHeight
    );
  });
  assert.ok(visible, "A tap should reveal the explanation below the diagram");
  for (const [query, key] of [
    ["красная точка", "status"],
    ["ворктри", "child"],
    ["иконки", "current"],
    ["скрытый запрос", "ask"],
  ]) {
    await page.click("#find");
    await page.fill("#query", query);
    await page.keyboard.press("Enter");
    await selected(key);
  }
  await page.click('.orca-detail a[href="#commands/ask"]');
  await page.waitForSelector('[data-command="ask"][open]');
  await page.click('[data-command="ask"] a[href="#orca/ask"]');
  await selected("ask");
  await go("#orca/__proto__");
  await selected("current");
}

async function handbook(page, go) {
  for (const [route, target] of [
    ["commands/direct", "commands/assist"],
    ["commands/assist", "commands/slots"],
    ["commands/slots", "resources/load"],
    ["resources/choice", "commands/recommend"],
    ["commands/recommend", "resources/measures"],
    ["resources/measures", "study/development"],
    ["commands/accept", "resources/worktrees"],
    ["resources/worktrees", "commands/cleanup"],
    ["commands/cleanup", "resources/worktrees"],
  ]) {
    await go("#" + route);
    const panel = page.locator(route.startsWith("resources") ? ".page" : "[data-command][open]");
    const next = panel.locator(`a[href="#${target}"]`);
    await next.waitFor();
    for (const width of widths) {
      await page.setViewportSize({ width, height: 850 });
      const layout = await panel.evaluate((el) => ({
        page: document.documentElement.scrollWidth <= innerWidth,
        panel: el.scrollWidth <= el.clientWidth + 1,
        flags: [...el.querySelectorAll(".option-name")].every((opt) => opt.getClientRects().length === 1),
      }));
      assert.deepEqual(layout, { page: true, panel: true, flags: true }, route + " at " + width);
    }
    await next.click();
    await page.waitForURL((url) => url.hash === "#" + target, { timeout: 4000 });
    await page.reload();
    assert.equal(await page.evaluate(() => location.hash), "#" + target);
  }
  for (const [query, cmd] of [
    ["--external-check", "recommend"],
    ["--critical", "recommend"],
    ["--work-s", "recommend"],
    ["--save-tokens", "assist"],
    ["--confirmed-owner-gone", "slots"],
    ["--follow-up", "accept"],
    ["--priority", "recommend"],
    ["--single-file", "team plan"],
    ["--guard", "team finish"],
    ["cleanup", "cleanup"],
  ]) {
    await page.click("#find");
    await page.fill("#query", query);
    await page.keyboard.press("Enter");
    await page.locator(`details[data-command="${cmd}"][open]`).waitFor();
  }
}

async function research(page, go) {
  const tabs = ["development", "context", "code", "teams", "testing", "parallelism", "outcomes", "method"];
  const counts = [20, 24, 8];
  for (const [idx, k] of tabs.entries()) {
    await go("#study/" + k);
    await page.waitForSelector(".study-panel");
    assert.match(
      await page.locator(".study-tabs [aria-current]").getAttribute("href"),
      new RegExp("/" + k + "$"),
    );
    if (k === "testing") {
      assert.equal(await page.locator(".test-row").count(), 4);
      assert.equal(await page.locator(".test-row i").count(), 96);
      assert.match(await page.locator(".test-row").nth(2).innerText(), /11\/24/);
    }
    if (idx < 3) {
      assert.equal(await page.locator(".study-matrix tbody tr:not(.study-explain) td").count(), counts[idx]);
      if (k === "development") {
        assert.deepEqual(await page.locator("tfoot td b").allTextContents(), [
          "5 из 5",
          "4 из 5",
          "2 из 5",
          "3 из 5",
        ]);
        const raw = await page.locator("tfoot td small").allTextContents();
        assert.deepEqual(
          raw.map((v) => v.slice(-3)),
          ["5/5", "5/5", "3/5", "4/5"],
        );
      } else {
        assert.equal(await page.locator(".study-matrix tfoot").count(), 0);
      }
      const topic = page.locator(".study-topic").first();
      await topic.press("Enter");
      assert.equal(await page.locator(".study-explain:visible").count(), 1);
      await topic.press("Space");
      assert.equal(await page.locator(".study-explain:visible").count(), 0);
      await page.click("[data-metric=secondary]");
      assert.equal(await page.locator(".observed:visible").count(), 0);
      assert.ok(await page.locator(".secondary:visible").count());
      if (k === "context") {
        const text = await page.locator(".study-matrix").innerText();
        assert.match(text.replace(/\s/g, ""), /777499/);
        assert.match(text, /Нет данных/);
        assert.match(text, /6\/8/);
      }
    }
    for (const width of widths) {
      await page.setViewportSize({ width, height: 860 });
      const issues = await page.evaluate(() => {
        const problems = [];
        if (document.documentElement.scrollWidth > innerWidth) problems.push("document");
        for (const el of document.querySelectorAll(
          "nav, .study-panel, .study-tab, .study-cell, .study-head, .time-group, .study-outcome, .time-row, .study-note",
        )) {
          if (el.scrollWidth > el.clientWidth + 1) problems.push(el.className || el.tagName);
        }
        for (const cell of document.querySelectorAll(".study-cell")) {
          const right = cell.querySelector(".score").getBoundingClientRect();
          const left = [...cell.querySelectorAll("b,.study-empty")]
            .map((n) => n.getBoundingClientRect())
            .find((n) => n.width);
          if (left && left.right > right.left) problems.push("metric overlaps " + cell.innerText);
        }
        return problems;
      });
      assert.deepEqual(issues, [], k + " " + width + "px " + issues.join(", "));
    }
    if (idx < 3) {
      await page.click("[data-metric=observed]");
      assert.equal(await page.locator(".secondary:visible").count(), 0);
    }
  }
  await page.click('a[href="#study/teams"]');
  assert.equal(await page.locator(".time-group").count(), 3);
  await page.goBack();
  await page.waitForSelector(".study-method");
  await page.goForward();
  await page.waitForSelector(".time-chart");
  await page.click('a[href="#study/context"]');
  await page.reload();
  await page.waitForSelector('[aria-current][href="#study/context"]');
  await page.click('.study-matrix a[href="#models/opencode2"]');
  assert.match((await page.locator(".model[open]").innerText()).replace(/\s/g, ""), /341,4/);
  await page.click("#find");
  await page.fill("#query", "SQLite");
  await page.keyboard.press("Enter");
  await page.waitForSelector(".study-matrix");
  await page.click("#theme");
  await page.setViewportSize({ width: 360, height: 780 });
  await page.click('a[href="#study/context"]');
  await page.click("[data-metric=secondary]");
  await page.locator(".study-topic").last().click();
  assert.equal(await page.locator(".study-explain:visible").count(), 1);
  await go("#resources/policy");
  await page.getByText(/kimi_session_expired/).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}

async function parallelGuide(page, go) {
  await go("#team/parallel");
  await page.click('.team-evidence a[href="#study/parallelism"]');
  await page.waitForSelector('.study-tabs [aria-current][href="#study/parallelism"]');
  assert.equal(await page.locator("[data-trial]").count(), 4);
  const selected = page.locator('[data-trial][aria-pressed="true"]');
  assert.equal(await selected.getAttribute("data-trial"), "adaptive");
  const runs = await page.evaluate(() => skill.parallelism.runs);
  for (const [id, run] of Object.entries(runs)) {
    const button = page.locator(`[data-trial="${id}"]`);
    await button.press(id === "four" ? "Space" : "Enter");
    assert.equal(await selected.getAttribute("data-trial"), id);
    assert.equal(await page.evaluate(() => document.activeElement.dataset.trial), id);
    assert.equal(await page.locator(".trial-lane").count(), run.timeline.length);
    assert.equal(await page.locator(".trial-fix").count(), run.followups.length);
    assert.equal(await page.locator(".trial-stop").count(), run.interruptions.length);
    const real = await page.locator(".trial-real").innerText();
    assert.ok(real.includes("времени тесты " + (run.caught_timing ? "нашли" : "пропустили")));
    assert.ok(real.includes("Markdown — " + (run.caught_markdown ? "нашли" : "пропустили")));
    const labels = await page
      .locator(".trial-lane a")
      .evaluateAll((nodes) => nodes.map((el) => el.hash.replace("#models/", "")).sort());
    assert.deepEqual(labels, run.timeline.map((row) => row.agent).sort());
    assert.ok(
      (await button.innerText()).includes(run.wall_s.toFixed(1).replace(".", ",").replace(/,0$/, "")),
    );
    for (const width of widths) {
      await page.setViewportSize({ width, height: 720 });
      const bad = await page.evaluate(() =>
        [...document.querySelectorAll("html,.trial,.trial-lane,.trial-metrics,.trial-caption,[data-trial]")]
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => el.className || el.tagName),
      );
      assert.deepEqual(bad, [], id + " " + width + "px");
    }
  }
  await page.setViewportSize({ width: 360, height: 800 });
  const transitioning = await page.evaluate(() => {
    document.querySelector("#theme").click();
    return document
      .getAnimations()
      .some(
        (animation) =>
          ["color", "background-color"].includes(animation.transitionProperty) &&
          animation.playState === "running",
      );
  });
  assert.equal(transitioning, false);
  await page.click('[data-trial="four"]');
  await page.locator('.trial-lane a[href="#models/opencode2"]').click();
  await page.waitForSelector('.model[open][data-agent="opencode2"]');
  await page.click("#find");
  await page.fill("#query", "ускорение разработки");
  await page.keyboard.press("Enter");
  await page.waitForSelector(".trial-detail");
  await page.reload();
  await page.waitForSelector(".trial-lane");
  assert.equal(await page.evaluate(() => location.hash), "#study/parallelism");
  const jobs = Object.values(runs).flatMap((run) => run.timeline);
  for (const agent of new Set(jobs.map((row) => row.agent))) {
    await go("#models/" + agent);
    const section = page.locator(".model[open] .model-trial");
    await section.waitFor();
    const values = await section.locator("b").allTextContents();
    assert.deepEqual(values, jobs.filter((row) => row.agent === agent).map((row) =>
      row.execution_s.toLocaleString("ru-RU", {maximumFractionDigits: 1}) + " с"
    ));
    const content = await section.innerText();
    assert.match(content, /до первого отчёта/);
    if (agent === "cursor") assert.match(content, /модель ответа неизвестна/);
    if (agent === "codex") assert.match(content, /101,4/);
    if (agent === "opencode2") assert.match(content, /по лимиту/);
    for (const width of [320, 360, 768, 1050, 1440]) {
      await page.setViewportSize({ width, height: 850 });
      assert.ok(await section.evaluate((el) =>
        [el, ...el.querySelectorAll(".field-list > div, span, b")].every(
          (node) => node.scrollWidth <= node.clientWidth + 1
        )
      ), agent + " " + width + "px");
    }
    await section.locator("a").click();
    await page.waitForSelector(".trial-lane");
  }
}

async function pairedGuide(page, go) {
  await go("#team/balanced");
  const open = () => page.waitForSelector('.study-tabs [aria-current][href="#study/outcomes"]');
  await page.locator('.priority-foot a[href="#study/outcomes"]').press("Enter");
  await open();
  const data = await page.evaluate(() => skill.paired);
  const row = page.locator(".paired-case");
  assert.equal(await row.count(), 4);
  const times = Object.values(data.cases).flatMap((r) => [r.codex.mean_s, r.balanced.mean_s]);
  const bars = await page
    .locator(".pair-series .pair-time i")
    .evaluateAll((nodes) => nodes.map((el) => parseFloat(el.style.width)));
  assert.equal(bars.length, times.length);
  bars.forEach((pct, i) => assert.ok(Math.abs(pct - (100 * times[i]) / Math.max(...times)) < 0.001));
  const fit = async (view, selector) => {
    for (const width of widths) {
      await page.setViewportSize({ width, height: 750 });
      const problems = await page.evaluate(
        (sel) =>
          [...document.querySelectorAll(sel)]
            .filter((el) => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
            .map((el) => [el.className || el.tagName, el.scrollWidth, el.clientWidth]),
        "html," + selector,
      );
      assert.deepEqual(problems, [], view + " at " + width);
    }
  };
  for (const [key, item] of Object.entries(data.cases)) {
    const block = page.locator(`.paired-case[data-case="${key}"]`);
    await block.locator("summary").press("Space");
    assert.equal(await block.locator(".pair-repeat:visible").count(), 2);
    assert.equal(await block.locator(".pair-control:visible").count(), item.control ? 1 : 0);
    assert.deepEqual(
      await block.locator(".pair-score b").allTextContents(),
      [...item.codex.first, ...item.balanced.first].map((v) => v + "/" + item.total),
    );
  }
  assert.match(await page.locator('[data-case="widgets"] .pair-more').innerText(), /37\/38 → 38\/38/);
  for (const view of ["quality", "time"]) {
    const button = page.locator(`[data-paired="${view}"]`);
    await button.press(view === "quality" ? "Enter" : "Space");
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    assert.ok(await button.evaluate((el) => document.activeElement === el));
    assert.equal(await page.locator(".paired-case[open]").count(), 4);
    assert.equal(await page.locator(".pair-score:visible").count(), view === "time" ? 0 : 16);
    assert.equal(await page.locator(".pair-series .pair-time:visible").count(), view === "time" ? 8 : 0);
    assert.deepEqual(
      await page.locator(".pair-total:visible strong").allTextContents(),
      view === "quality" ? ["6 из 8", "2 из 8", "0 из 8"] : ["8 мин 38 с", "15 мин 5 с", "+74,7 %"],
    );
    await page.click("#theme");
    await fit(
      view,
      ".paired,.paired-case summary,.pair-total,.pair-series,.pair-score,.pair-grid,.pair-more,.pair-repeat",
    );
    assert.equal(await page.evaluate(() => location.hash), "#study/outcomes");
  }
  await page.goBack();
  await page.waitForSelector(".team-policy");
  await page.goForward();
  await open();
  for (const [agent, profile] of Object.entries(data.profiles)) {
    await go("#models/" + agent);
    const panel = page.locator(".model[open] .model-paired");
    await panel.waitFor();
    const values = Object.values(profile.execution_s).flatMap((items) => Object.values(items).flat());
    const expected = values.map((n) => n.toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + "\u00a0с");
    assert.deepEqual(await panel.locator(".field-list div:not(:first-child) b").allTextContents(), expected);
    assert.doesNotMatch(await panel.innerText(), /undefined|NaN/);
    if (agent === "cursor") assert.match(await panel.innerText(), /только настройка запуска/);
    await fit(agent, ".model[open] .model-paired,.model[open] .model-paired .field-list > div");
    await panel.locator('a[href="#study/outcomes"]').click();
    await open();
  }
  for (const name of ["choice", "measures"]) {
    await go("#resources/" + name);
    await page.locator('.page a[href="#study/outcomes"]').first().click();
    await open();
  }
  await go("#overview");
  await page.click("#find");
  await page.fill("#query", "парные замеры");
  await page.keyboard.press("Enter");
  await open();
}

async function deliveryGuide(page, go) {
  await go("#team/tests");
  const policy = page.locator(".priority-switch [aria-current]");
  assert.equal(await policy.count(), 1);
  const facts = await page.evaluate(() => {
    const {solo, adaptive} = skill.parallelism.runs;
    return [solo.expected_s, solo.wall_s, adaptive.expected_s, adaptive.wall_s];
  });
  const chart = page.locator(".estimate-row");
  assert.equal(await chart.count(), facts.length);
  for (const [i, number] of facts.entries()) {
    const row = chart.nth(i);
    const percent = await row.locator("i").evaluate(el => parseFloat(el.style.width));
    assert.ok(Math.abs(percent - number * 100 / Math.max(...facts)) < 0.001);
    assert.equal(await row.locator("b").innerText(), number.toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + " с");
  }
  await policy.press("ArrowRight");
  await page.waitForURL("**#team/speed?plan=tests");
  assert.ok(await policy.evaluate(el => el === document.activeElement));
  await page.reload();
  assert.equal(await policy.innerText(), "Скорость");
  assert.equal(await page.locator(".team-switch [aria-current]").getAttribute("href"), "#team/tests");
  await policy.press("ArrowRight");
  await page.waitForURL("**#team/quota?plan=tests");
  await page.goBack();
  await page.waitForSelector('.priority-switch [aria-current][href="#team/speed?plan=tests"]');
  await page.goForward();
  await page.waitForSelector('.priority-switch [aria-current][href="#team/quota?plan=tests"]');
  const priorities = await page.evaluate(() => skill.team.priorities);
  for (const key of priorities) {
    await page.click(`.priority-switch a[href="#team/${key}?plan=tests"]`);
    assert.equal(await page.locator(".priority-body code").innerText(), "--priority " + key);
    for (const width of [...widths, 375, 681]) {
      await page.setViewportSize({width, height: 700});
      const bad = await page.evaluate(() => [...document.querySelectorAll(
        "html,.team-policy,.priority-head,.priority-switch,.priority-switch a,.priority-body,.delivery-study,.estimate-row,.estimate-chart"
      )].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName));
      assert.deepEqual(bad, [], key + " at " + width);
    }
  }
  await page.click(".delivery-study a[href='#commands/team%20plan']");
  await page.waitForSelector('[data-command="team plan"][open]');
  await page.click("#find");
  await page.fill("#query", "cold_margin_s плавный запас");
  await page.keyboard.press("Enter");
  await page.waitForSelector('.priority-switch [aria-current][href="#team/balanced"]');
  assert.match(await page.locator(".priority-body").innerText(), /required_gain_s/);
  await page.click("#find");
  await page.fill("#query", "приоритет баланс");
  await page.keyboard.press("Enter");
  await page.waitForSelector('.priority-switch [aria-current][href="#team/balanced"]');
  await page.locator(".delivery-study a[href='#study/parallelism']").click();
  await page.click('.study-notes a[href="#commands/team%20finish"]');
  await page.waitForSelector('[data-command="team finish"][open]');
  await page.click("#find");
  await page.fill("#query", "test_buffer_s");
  await page.keyboard.press("Enter");
  await page.waitForURL("**#resources/load");
  assert.match(await page.locator("main").innerText(), /Запас времени на тесты/);
  await go("#team/quota?plan=__proto__");
  assert.equal(await page.locator(".team-switch [aria-current]").getAttribute("href"), "#team/parallel");
}

async function teamGuide(page, go) {
  await go("#overview/strategy");
  await page.click('.inspector a[href="#team/parallel"]');
  assert.match(await page.locator(".team-columns").innerText(), /Общего лимита участников нет/);
  await page.click('.team-columns a[href="#resources/load"]');
  await page.waitForSelector(".facts");
  assert.deepEqual(await page.locator(".facts b").allTextContents(), [
    "Нет",
    "По подписке",
    `До ${await page.evaluate(() => skill.defaults.max_local)} одновременно`,
  ]);
  assert.match(await page.locator(".page").innerText(), /max_local/);
  assert.equal(await page.locator('.page a[href="#team/parallel"]').count(), 1);
  await page.click("#find");
  assert.match(await page.locator(".page").innerText(), /AI Model Platform/);
  for (const text of ["platform.json", "KV-кэша", "max_parallel", "max_local", "Максимум одновременных участников"]) {
    await page.fill("#query", text);
    assert.equal(await page.locator("#hits a").first().getAttribute("href"), "#resources/load");
  }
  await page.keyboard.press("Escape");
  for (const width of widths) {
    await page.setViewportSize({ width, height: 760 });
    assert.ok(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll(".facts div")].every((el) => el.scrollWidth <= el.clientWidth + 1),
      ),
      "load at " + width,
    );
  }
  await page.goBack();
  await page.waitForSelector(".team-switch");
  assert.equal(await page.locator(".team-switch a").count(), 5);
  assert.equal(await page.locator(".team-mode").count(), 5);
  assert.deepEqual(
    await page
      .locator(".team-process a")
      .evaluateAll((links) => links.map((link) => decodeURIComponent(link.hash))),
    ["plan", "start", "launch", "replan", "finish"].map((name) => "#commands/team " + name),
  );
  assert.equal(
    await page.locator('[data-mode-name="child"] a[href="#commands/team%20integrate"]').count(),
    1,
  );
  assert.match(await page.locator(".team-evidence dl").innerText(), /97,46/);
  const active = (key) => page.waitForSelector(`.team-switch a[aria-current][href="#team/${key}"]`);
  await active("parallel");
  await page.locator(".team-switch [aria-current]").press("ArrowDown");
  await active("research");
  await page.goBack();
  await active("parallel");
  await page.goForward();
  await active("research");
  await page.reload();
  await active("research");
  for (const [key, lanes] of Object.entries({ solo: 1, tests: 2, parallel: 3, research: 2, review: 1 })) {
    await page.click(`.team-switch a[href="#team/${key}"]`);
    await active(key);
    assert.equal(await page.locator(".team-lanes li").count(), lanes);
    assert.equal(await page.locator("nav [aria-current]").getAttribute("href"), "#team");
    for (const width of [...widths, 375, 415, 620, 621, 681, 876, 941, 1025, 1051, 1261]) {
      await page.setViewportSize({ width, height: 760 });
      const bad = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            "html,.bar,nav,nav a,.team-stage,.team-switch,.team-switch a,.team-lanes li,.team-edge,.team-graph,.team-mode summary,.team-process,.team-evidence dl",
          ),
        ]
          .filter((el) => {
            // Diagram connectors intentionally extend beyond cards. Their contents must not.
            if (el.matches(".team-lanes li,.team-edge")) {
              const range = document.createRange();
              range.selectNodeContents(el);
              const box = el.getBoundingClientRect(),
                content = range.getBoundingClientRect();
              return (
                content.left < box.left - 1 ||
                content.right > box.right + 1 ||
                content.top < box.top - 1 ||
                content.bottom > box.bottom + 1
              );
            }
            return el.scrollWidth > el.clientWidth + 1;
          })
          .map((el) => el.className || el.tagName),
      );
      assert.deepEqual(bad, [], key + " at " + width + "px: " + bad);
    }
  }
  await page.click("#theme");
  await page.setViewportSize({ width: 320, height: 680 });
  await page.click('[data-mode-name="child"] summary');
  await page.waitForURL("**#team/child?plan=review");
  await page.reload();
  await active("review");
  await page.waitForSelector('[data-mode-name="child"][open]');
  await page.click('[data-mode-name="child"] summary');
  await page.waitForURL("**#team/review");
  await go("#orca");
  await page.click('.orca-rules a[href="#team/native"]');
  await page.waitForSelector('[data-mode-name="native"][open]');
  await go("#team");
  await page.click("#find");
  await page.fill("#query", "субагент Codex");
  await page.keyboard.press("Enter");
  await page.waitForSelector('[data-mode-name="native"][open]');
  await page.click('[data-mode-name="native"] a');
  await page.waitForSelector('[data-command="team done"][open]');
  await page.click('[data-command="team done"] a');
  await active("parallel");
  await page.click('.team-process a[href="#commands/team%20launch"]');
  await page.waitForSelector('[data-command="team launch"][open]');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await go("#team/__proto__");
  await active("solo");
}

async function run(engine) {
  for (const [suite, total] of [
    ["browser", 16],
    ["navigation", 4],
  ]) {
    const checks = path.resolve(__dirname, "../study/checks/" + suite + ".cjs");
    const result = JSON.parse(
      execFileSync(process.execPath, [checks, __dirname, app, engine], {
        encoding: "utf8",
        timeout: 100000,
        stdio: ["ignore", "pipe", "inherit"],
      }),
    );
    assert.equal(Object.keys(result).length, total);
    assert.ok(Object.values(result).every(Boolean), JSON.stringify(result));
    console.log(engine, suite, total, "passed");
  }
  await preview(app, research, engine);
  console.log(engine, "study sections, controls, navigation and", widths.length, "viewports passed");
  await preview(app, pairedGuide, engine);
  console.log(engine, "paired outcomes, metric bars, model evidence and keyboard passed");
  await preview(app, parallelGuide, engine);
  console.log(engine, "four run timelines, search, keyboard and model navigation passed");
  await preview(app, handbook, engine);
  console.log(engine, "recommendations, cleanup, search, links and", widths.length, "viewports passed");
  await preview(app, orcaGuide, engine);
  console.log(engine, "Orca diagrams, callouts, search, resizing and keyboard navigation passed");
  await preview(app, teamGuide, engine);
  console.log(engine, "team plans, modes, commands, search, history and responsive diagrams passed");
  await preview(app, deliveryGuide, engine);
  console.log(engine, "delivery priorities, real forecast bars, keyboard, history and guide links passed");
}
(async () => {
  for (const engine of ["chromium", "webkit"]) await run(engine);
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
