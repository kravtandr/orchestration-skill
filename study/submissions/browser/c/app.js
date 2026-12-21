"use strict";
const $ = (selector) => document.querySelector(selector);
const main = $("#main");
const paths = {
  layers: "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5",
  moon: "M20.6 14A9 9 0 0 1 10 3.4a9 9 0 1 0 10.6 10.6Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M20 4l-1.5 1.5m-13 13L4 20",
  map: "M9 3h6v6H9zM3 16h6v5H3zm12 0h6v5h-6zM12 9v3.5M6 16v-3.5h12V16",
  list: "M8 5h13M8 12h13M8 19h13M3 5h.2M3 12h.2M3 19h.2",
  right: "m9 6 6 6-6 6",
  left: "m15 6-6 6 6 6",
  arrow: "M3 12h17m-7-7 7 7-7 7",
  plus: "M4 12h16M12 4v16",
  close: "M6 6l12 12M6 18 18 6",
  down: "m6 9 6 6 6-6",
  check: "m5 12 4 4L19 6",
  split: "M4 4h6v5H4zM14 15h6v5h-6zM4 15h6v5H4zM7 9v6m0-3h8q2 0 2 2v1",
  users:
    "M14 8a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0ZM3 20v-1a5.5 5.5 0 0 1 5.5-5.5h4A5.5 5.5 0 0 1 18 19v1M17 5q5 3 0 6M20 15q2 1 2 5",
  user: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
  shield: "M12 2Q9 5 4 5v6q0 7 8 11 8-4 8-11V5q-5 0-8-3Zm-3.5 9.7 2.5 2.5 5-5",
  target: "M21 12a9 9 0 1 1-9-9m4.7 8A5 5 0 1 1 13 7.1M12 12l6-6V3l3-2v3h3l-3 3h-3",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2",
  coins:
    "M16 6c0 4-13 4-13 0s13-4 13 0ZM3 6v10c0 3 5 3.5 6 3.5M3 11c0 2 3 3 6 3M16 6v3m6 7a5 5 0 1 1-10 0 5 5 0 1 1 10 0Z",
  cpu: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3",
  file: "M5 2h10l4 4v16H5zM14 2v5h5M9 12h6M9 16h5",
  chart: "M3 3v18h18M8 16v-4m5 4V6m5 10V9",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
  refresh: "M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
  terminal: "m4 6 6 6-6 6m9 0h7",
  chat: "M3 4h18v13H9l-6 4zM8 9h8m-8 4h4",
  branch: "M6 3v13m3 2a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm12-12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm-3 3q0 7-9 8",
  filter: "M2 4h20l-8 9v6l-4 2v-8Z",
  alert: "M12 2 1.5 21h21ZM12 9v4m0 4v.2",
  pointer: "M4 3l16 8-7 2-2 7Z",
  expand: "M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5",
  shrink: "M9 4v5H4m11-5v5h5M9 20v-5H4m11 5v-5h5",
};
const icon = (name, size = 20) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
const tile = (name, tone = "violet") => `<span class="symbol ${tone}">${icon(name, 24)}</span>`;
const link = (title, url) => `<a class="link" href="#${url}">${title}${icon("arrow", 17)}</a>`;
const escapeHTML = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const ids = Object.keys(nodes);
const small = matchMedia("(max-width: 620px)");
let view = "map",
  active = "",
  section = "",
  filter = "all";

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("#theme").innerHTML = icon(dark ? "sun" : "moon");
  $("#theme").setAttribute("aria-label", dark ? "Включить светлую тему" : "Включить тёмную тему");
}
let darkTheme = false;
try {
  darkTheme = localStorage.getItem("orca-guide-theme") === "dark";
} catch {}
setTheme(darkTheme);
$("#theme").onclick = () => {
  setTheme(document.documentElement.dataset.theme !== "dark");
  try {
    localStorage.setItem("orca-guide-theme", document.documentElement.dataset.theme);
  } catch {}
};
$("#revision").textContent = "Редакция скилла · " + skill.revision.slice(0, 8);
$("nav").innerHTML = Object.entries(pages)
  .map(([id, [label]]) => `<a href="#${id}">${label}</a>`)
  .join("");

function overview(id) {
  const node = nodes[id],
    i = ids.indexOf(id);
  const arrows = [-1, 1]
    .map(
      (d) =>
        `<a class="icon-button" href="#overview/${ids[(i + ids.length + d) % ids.length]}" aria-label="${d < 0 ? "Предыдущий" : "Следующий"} узел">${icon(d < 0 ? "left" : "right", 18)}</a>`,
    )
    .join("");
  const list = ids
    .map(
      (k) =>
        `<a href="#overview/${k}" data-node="${k}" ${k === id ? 'aria-current="true"' : ""}>${tile(nodes[k].icon, nodes[k].tone)}${nodes[k].name}${icon("right", 17)}</a>`,
    )
    .join("");
  const modes = `<div class="switch" aria-label="Представление" role="group">${["map", "list"]
    .map(
      (k) => `
    <button data-mode="${k}" aria-pressed="${view === k}">${icon(k, 17)}${k === "map" ? "Схема" : "Список"}</button>`,
    )
    .join("")}</div>`;
  return `${intro(modes)}
    <div class="board">
      ${
        view === "map"
          ? `<div class="canvas">
        ${diagram(id, small.matches)}
        <div class="hint">${icon("pointer", 16)}Выберите узел схемы</div>
        <button class="icon-button" id="expand" aria-label="Увеличить схему">${icon("expand", 18)}</button>
      </div>`
          : `<div class="node-list">${list}</div>`
      }
      <article class="inspector" aria-live="polite" aria-atomic="true">
        <div class="inspector-top">${tile(node.icon, node.tone)}
          <div class="pager"><span>${i + 1} из ${ids.length}</span>${arrows}</div>
        </div>
        <h2>${node.name}</h2>
        <p>${node.lead}</p>
        <h3>${node.heading}</h3>
        <ul>${node.points.map(([image, txt]) => `<li>${icon(image, 19)}<span>${txt}</span></li>`).join("")}</ul>
        ${link(...node.link)}
      </article>
    </div>
    <section class="principles">
      <h2>Ключевые принципы</h2>
      <div class="cards">${principles
        .map(
          ([image, title, description, detail, url], index) => `
        <details><summary>${tile(image, ["violet", "blue", "green"][index])}<b>${title}</b>${icon("plus", 18)}</summary>
        <p>${description} ${detail}</p>${link("Подробнее", url)}</details>`,
        )
        .join("")}</div>
    </section>`;
}

function intro(control = "") {
  const [, title, lead] = pages[section];
  return `<div class="title"><div><h1>${title}</h1><p>${lead}</p></div>${control}</div>`;
}
function chapters(items, id, title, content) {
  return `${intro()}<div class="book">
    <div class="toc">${Object.entries(items)
      .map(
        ([key, [label, image]]) =>
          `<a href="#${section}/${key}" ${key === id ? 'aria-current="true"' : ""}>${icon(image)}${label}</a>`,
      )
      .join("")}</div>
    <article class="page"><h2>${title}</h2>${content}</article>
  </div>`;
}
function strategyPage(id) {
  const choices = { choice: ["Как выбрать", "split"], ...strategies };
  if (id === "choice") {
    const options = Object.entries(strategies)
      .map(
        ([key, [title, , lead]]) =>
          `<a href="#strategies/${key}"><b>${title}</b>${icon("arrow", 17)}<p>${lead}</p></a>`,
      )
      .join("");
    return chapters(
      choices,
      id,
      "Как выбрать стратегию",
      `<p class="lead">Координатор сопоставляет пользу от разделения работы с затратами на передачу контекста и проверку.</p><div class="options">${options}</div>`,
    );
  }
  const [name, , lead, ...text] = strategies[id];
  const next = {
    solo: "overview/task",
    research: "commands/ask",
    parallel: "commands/dispatch",
    review: "commands/verify",
    escalate: "commands/record",
  };
  return chapters(
    choices,
    id,
    name,
    `<p class="lead">${lead}</p>
    ${text.map((s, i) => `<h3>${["Как организовать работу", "Как проверить результат", "Когда пересмотреть план"][i]}</h3><p>${s}</p>`).join("")}
    ${link(["Анализ задачи", "Об изолированном запросе", "О запуске воркера", "О проверке результата", "Об оценке работы"][Object.keys(strategies).indexOf(id)], next[id])}`,
  );
}
function resources(id) {
  const [name, , items] = resourceSections[id];
  const info = {
    quota: Object.entries(defaults.reserve_pct).map(([k, v]) => [agentNames[k] || k, v + " п. п."]),
    load: [
      ["Всего работ", defaults.max_parallel],
      ["Из них локальных", defaults.max_local],
    ],
    policy: [
      ["Платные маршруты", defaults.allow_metered ? "По разрешению" : "Выключены"],
      ["Непроверенные", defaults.allow_unverified ? "По разрешению" : "Выключены"],
    ],
  }[id];
  const data = info
    ? `<div class="facts">${info.map(([k, v]) => `<div><span>${escapeHTML(k)}</span><b>${v}</b></div>`).join("")}</div>
    <p class="note">${id === "quota" ? "Резерв по подпискам" : "Ограничения"} по умолчанию. Личные настройки могут отличаться.</p>`
    : "";
  return chapters(
    resourceSections,
    id,
    name,
    data +
      items.map(([k, v]) => `<h3>${k}</h3><p>${v}</p>`).join("") +
      link(
        id === "proof" ? "О проверке сессий" : "О проверке маршрута",
        id === "proof" ? "commands/verify" : "commands/inspect",
      ),
  );
}

function modelTitle(id) {
  return (
    {
      "gpt-6.3-astra": "GPT-6.3 Astra",
      "composer-2.5": "Composer 2.5",
      "kimi-code/k3.1-pro-highspeed": "Kimi K3.1 Pro Highspeed",
      "litellm/qwen4-35b-a3b-w4a16-think": "Qwen4 Think",
    }[id] || id
  );
}
const routes = Object.entries(skill.routes).map(([key, policy]) => {
  const name = agentNames[key] || key;
  const profiles = Object.keys(skill.cards)
    .filter((k) => k.startsWith(key + "/"))
    .map((k) => k.slice(key.length + 1));
  const names = [
    ...new Set([...profiles, ...(policy.included || []), ...(policy.configured ? [policy.configured] : [])]),
  ];
  const card = skill.cards[key + "/" + names[0]] || skill.cards[key];
  const sample = card?.calibration?.results.find((row) => row.strategy !== "legacy");
  return { key, name, policy, names, title: names.map(modelTitle).join(", ") || name, card, sample };
});
const seconds = (value) =>
  value.toLocaleString("ru-RU", { minimumFractionDigits: 3, maximumFractionDigits: 3 }) + " с";

function measurements(card, sample) {
  if (!sample) return "";
  const metric = (label, value) => `<span><span>${label}</span><b>${value}</b></span>`;
  const context = card.context_tokens.toLocaleString("ru-RU");
  return `<span class="metrics">
    ${metric("Медиана", seconds(sample.median_s))}
    ${metric("Верно", sample.correct + " / " + sample.total)}
    ${metric("Окно, токенов", (card.context_source ? "≈ " : "") + context)}
  </span>`;
}

function measurementDetails(card) {
  if (!card?.calibration) return "";
  const source = card.context_source
    ? ` <a class="source" target="_blank" rel="noopener noreferrer" href="${escapeHTML(card.context_source)}">Ответ Cursor</a>`
    : "";
  return `<h3>Время каждого прогона</h3>
    ${card.calibration.results
      .map((run) => {
        const times = run.runs_s.map(seconds).join(" · ");
        if (run.strategy === "legacy")
          return `<h3>С черновиком Qwen4 Think</h3><p>${times}. Медиана ${seconds(run.median_s)}, верно ${run.correct} из ${run.total}. Время включает подготовку черновика и проверку в Codex.</p>`;
        return `<p class="run-times">${times}</p>
        <p>${run.proof === "verified" ? "Модель подтверждена по журналу сессии. " : ""}${escapeHTML(card.measurement_note || "")}</p>`;
      })
      .join("")}
    <h3>Контекст</h3><p>${escapeHTML(card.context_note)}${source}</p>`;
}

function modelCard({ key, name, policy, names, title, card, sample }, expanded) {
  const reserve = defaults.reserve_pct[policy.provider];
  const label = policy.billing;
  const iconName =
    { codex: "terminal", cursor: "pointer", opencode2: "cpu", kimi: "layers" }[key] || "layers";
  const tone = { subscription: "violet", local: "green", metered: "gold", unknown: "blue" }[label];
  const hint = card?.reported_tps
    ? `≈ ${card.reported_tps} ток/с по данным владельца`
    : policy.quota_multiplier
      ? `Расход квоты ×${policy.quota_multiplier}`
      : sample?.proof === "launch"
        ? "Только настройка запуска"
        : sample
          ? "Модель подтверждена"
          : "";
  return `<details class="model" data-agent="${escapeHTML(key)}" ${expanded ? "open" : ""}>
    <summary><span class="row">${tile(iconName, tone)}<span class="billing">${billing[label]}</span>${icon("down", 19)}</span>
      <strong>${escapeHTML(title)}</strong>
      <span class="sub">${escapeHTML(card?.mode || (title === name ? "ID в Orca · " + key : "Агент " + name))}</span>
      ${measurements(card, sample)}
      ${hint ? `<span class="model-hint">${icon(sample?.proof === "launch" ? "pointer" : policy.quota_multiplier ? "coins" : card.reported_tps ? "cpu" : "shield", 16)}${escapeHTML(hint)}</span>` : ""}
      <span class="descr">${card ? escapeHTML(card.use) : "В конфигурации указан способ оплаты. Рекомендаций по специализации пока нет."}</span>
    </summary>
    <div class="extra">
      ${measurementDetails(card)}
      ${card ? `<h3>На что обратить внимание</h3><p>${escapeHTML(card.watch)}</p>` : ""}
      ${skill.cards[key] && skill.cards[key] !== card ? `<p>${escapeHTML(skill.cards[key].watch)}</p>` : ""}
      ${key === "opencode2" ? "<p>Оба пути идут через LiteLLM. В режиме ask нет инструментов. Воркер dispatch работает внутри Orca с отдельной проверкой авторизации.</p>" : ""}
      ${key === "kimi" ? "<p>Orca использует профиль Kimi Code. Скилл проверяет модель по умолчанию и подключение через подписку до запуска, а затем сверяет модель по журналу вызовов.</p>" : ""}
      ${policy.pool ? `<p>Пул ${escapeHTML(policy.pool)}. Остальные модели требуют подтверждения тарифа.</p>` : ""}
      ${reserve != null ? `<p>Резерв по умолчанию — ${reserve} п. п.</p>` : ""}
      ${names.map((n) => `<code>${escapeHTML(n)}</code>`).join("")}
      ${link("Условия допуска", "resources/policy")}
    </div>
  </details>`;
}

function modelHash(id = "", selected = "all") {
  return (
    "#models" +
    (id ? "/" + encodeURIComponent(id) : "") +
    (selected !== "all" ? "?billing=" + encodeURIComponent(selected) : "")
  );
}

function decodeHash(value) {
  try {
    return decodeURIComponent(value);
  } catch {
    return "";
  }
}

function readModelRoute() {
  const raw = location.hash.slice(1);
  const queryAt = raw.indexOf("?");
  const path = queryAt < 0 ? raw : raw.slice(0, queryAt);
  const query = queryAt < 0 ? "" : raw.slice(queryAt + 1);
  const requestedId = decodeHash(path.startsWith("models/") ? path.slice(7) : "");
  const id = Object.hasOwn(skill.routes, requestedId) ? requestedId : "";
  const requestedFilter = new URLSearchParams(query).get("billing");
  let selected =
    requestedFilter !== null && Object.hasOwn(billing, requestedFilter) ? requestedFilter : "all";
  if (id && selected !== "all" && skill.routes[id].billing !== selected) selected = "all";
  return { id, filter: selected, hash: modelHash(id, selected) };
}

function models(id) {
  const choices = { all: "Все", ...billing };
  const selected = routes.filter((r) => filter === "all" || r.policy.billing === filter);
  const measured = selected
    .filter((r) => r.sample)
    .sort((a, b) => Number(a.sample.proof === "launch") - Number(b.sample.proof === "launch"));
  const other = selected.filter((r) => !r.sample);
  const grid = (items, type) =>
    `<div class="cards ${type}">${items.map((r) => modelCard(r, id === r.key)).join("")}</div>`;
  const info = measured[0]?.card.calibration;
  const counts = new Set(measured.map((r) => r.sample.runs_s.length));
  const repeats =
    counts.size === 1 ? `Повторов для каждой модели — ${measured[0].sample.runs_s.length}. ` : "";
  const date =
    info && new Date(info.date).toLocaleDateString("ru-RU", { timeZone: "UTC", dateStyle: "long" });
  return `${intro()}
    <div class="filters" role="group" aria-label="Фильтр по оплате">${Object.entries(choices)
      .map(([key, v]) => `<button data-filter="${key}" aria-pressed="${filter === key}">${v}</button>`)
      .join("")}${link("Как выбирают исполнителя", "resources/choice")}</div>
    ${
      info
        ? `<section class="bench">
      <div class="bench-head"><h2>Калибровка</h2><span>${date}</span></div>
      <p>${repeats}В каждом прогоне те же ${info.cases} коротких задач. Медиана рассчитана за весь набор без приёмки координатором.</p>
      ${grid(measured, "measured")}
    </section>`
        : ""
    }
    ${other.length ? `<section class="bench"><h2>Агенты без замеров</h2>${grid(other, "")}</section>` : ""}
    <p class="note">Замеры относятся к одной версии набора. Скорость разработки и качество на длинных входах оценивают отдельно. Доступность проверяют в Orca через ${link("inspect", "commands/inspect")}.</p>`;
}
function commands(id) {
  return `${intro()}<div class="command-grid">${groups
    .map(
      (g, i) => `
    <section><h2>${g}</h2>${Object.entries(manual)
      .filter(([, v]) => v[0] === i)
      .map(
        ([key, [, title, desc]]) => `
      <details data-command="${key}" ${key === id ? "open" : ""}>
        <summary><code>${key}</code><span>${title}</span>${icon("down", 18)}</summary>
        <div class="extra"><p>${desc}</p>
          ${key === "record" ? `<h3>Возможные исходы</h3>${skill.outcomes.map((s) => `<code>${escapeHTML(s)}</code>`).join("")}` : ""}
          ${skill.commands[key].length ? `<h3>Параметры</h3>${skill.commands[key].map((s) => `<code>${escapeHTML(s)}</code>`).join("")}` : ""}
          ${key === "verify" ? link("Уровни подтверждения", "resources/proof") : ""}
        </div>
      </details>`,
      )
      .join("")}</section>`,
    )
    .join("")}</div>`;
}

const search = $("#search"),
  query = $("#query");
const entries = [];
function index(title, href, keywords) {
  const category = pages[href.split("/")[0]][0];
  entries.push({ title, href, category, body: [title, keywords].flat(5).join(" ").toLowerCase() });
}
for (const [section, [name, heading, description]] of Object.entries(pages))
  index(heading, section, [name, description]);
for (const [key, n] of Object.entries(nodes)) index(n.name, "overview/" + key, [n.lead, n.points, n.label]);
for (const [section, items] of Object.entries({ strategies, resources: resourceSections }))
  for (const [key, [name, , ...text]] of Object.entries(items)) index(name, section + "/" + key, text);
for (const r of routes)
  index(r.title, "models/" + r.key, [
    r.name,
    r.key,
    r.names,
    billing[r.policy.billing],
    r.policy.pool || "",
    ...Object.entries(skill.cards)
      .filter(([k]) => k.split("/")[0] === r.key)
      .map(([, card]) => [
        card.use,
        card.watch,
        card.mode,
        card.context_note,
        card.measurement_note,
        card.context_tokens,
        card.context_tokens?.toLocaleString("ru-RU").replaceAll(" ", " "),
        card.reported_tps && `${card.reported_tps} ток/с ${card.reported_tps} tps`,
        card.calibration && "калибровка медиана контекст точность скорость",
      ]),
  ]);
for (const [key, [, title, text]] of Object.entries(manual))
  index(key + " · " + title, "commands/" + key, [
    text,
    skill.commands[key],
    key === "record" ? skill.outcomes : [],
  ]);

function searchResults() {
  const words = query.value.trim().toLowerCase().split(/\s+/);
  const results = entries.filter((e) => words.every((w) => e.body.includes(w)));
  function rank(item) {
    const term = words[0];
    const command = item.href.startsWith("commands/") && item.href.slice("commands/".length);
    if (command && skill.commands[command].includes(term)) return 3;
    if (item.title.toLowerCase().startsWith(term)) return 2;
    return item.title.toLowerCase().includes(term) ? 1 : 0;
  }
  results.sort((a, b) => rank(b) - rank(a));
  $("#hits").innerHTML =
    results
      .map((e) => `<a href="#${escapeHTML(e.href)}">${escapeHTML(e.title)}<small>${e.category}</small></a>`)
      .join("") || "<p>Совпадений нет. Попробуйте другое слово.</p>";
  $("#hits").scrollTop = 0;
}
$("#find").innerHTML =
  icon("search", 17) +
  `<span>Поиск</span><kbd>${/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>`;
$("#find").setAttribute("aria-label", $("#find").innerText.replace(/\s+/g, " ").trim() || "Поиск");
$("#magnifier").innerHTML = icon("search");
$("#close-search").innerHTML = icon("close");
$("#close-search").onclick = () => search.close();
$("#find").onclick = () => {
  query.value = "";
  searchResults();
  search.showModal();
  query.focus();
};
query.oninput = searchResults;
search.addEventListener("click", (e) => {
  if (e.target === search) search.close();
});
search.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target === query) {
    event.preventDefault();
    $("#hits a")?.click();
  }
  if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
  event.preventDefault();
  const options = [query, ...document.querySelectorAll("#hits a")];
  const delta = event.key === "ArrowDown" ? 1 : -1;
  options[(options.indexOf(document.activeElement) + delta + options.length) % options.length].focus();
});

function setOutsideInert(value) {
  document.querySelectorAll("header, .skip, .title, .principles, footer").forEach((el) => (el.inert = value));
}
function closeZoom() {
  document.body.classList.remove("zoom");
  setOutsideInert(false);
  const btn = $("#expand");
  if (btn) {
    btn.innerHTML = icon("expand", 18);
    btn.setAttribute("aria-label", "Увеличить схему");
  }
}
function render({ reset = false, focus = false, switching = false } = {}) {
  const raw = location.hash.slice(1);
  const queryAt = raw.indexOf("?");
  const [page, slug] = (queryAt < 0 ? raw : raw.slice(0, queryAt)).split("/");
  const modelRoute = page === "models" ? readModelRoute() : null;
  if (modelRoute && location.hash !== modelRoute.hash) history.replaceState(null, "", modelRoute.hash);
  const id = modelRoute
    ? modelRoute.id
    : decodeHash(slug || "") || (page === "resources" ? "quota" : "");
  const previous = section;
  section = Object.hasOwn(pages, page) ? page : "overview";
  const sub = {
    overview: nodes,
    strategies: { choice: true, ...strategies },
    resources: resourceSections,
    commands: manual,
    models: skill.routes,
  }[section];
  active = Object.hasOwn(sub, id) ? id : ["models", "commands"].includes(section) ? "" : Object.keys(sub)[0];
  if (previous !== section) {
    closeZoom();
    reset = true;
  }
  filter = modelRoute?.filter || "all";
  $("nav")
    .querySelectorAll("a")
    .forEach((a) => {
      if (a.hash === "#" + section) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  const selectedNav = $("nav [aria-current]");
  if ($("nav").scrollWidth > $("nav").clientWidth)
    $("nav").scrollLeft = selectedNav.offsetLeft - $("nav").offsetLeft - 10;
  const within = main.contains(document.activeElement);
  const expanded = [...document.querySelectorAll(".principles details")].map((d) => d.open);
  main.innerHTML = { overview, strategies: strategyPage, models, resources, commands }[section](active);
  document.title = pages[section][1] + " · Adaptive Orchestrator";
  if (section === "overview") {
    document.querySelectorAll(".principles details").forEach((d, i) => (d.open = !!expanded[i]));
    if (document.body.classList.contains("zoom")) {
      setOutsideInert(true);
      $("#expand").innerHTML = icon("shrink", 18);
      $("#expand").setAttribute("aria-label", "Свернуть схему");
    }
  }
  if (reset) window.scrollTo(0, 0);
  if (within || focus) (main.querySelector('[aria-current="true"]') || main).focus({ preventScroll: true });
  if ((section === "commands" || section === "models") && active) {
    const selected = main.querySelector("details[open]");
    selected?.scrollIntoView({ block: "center" });
    selected?.querySelector("summary").focus({ preventScroll: true });
  } else if (
    !switching &&
    matchMedia("(max-width:940px)").matches &&
    id &&
    !document.body.classList.contains("zoom")
  ) {
    const panel = main.querySelector(".inspector,.page");
    if (panel && panel.getBoundingClientRect().top > innerHeight * 0.6)
      panel.scrollIntoView({ block: "nearest" });
  }
}
document.addEventListener("click", (event) => {
  const anchor = event.target.closest("a");
  const hash = anchor?.getAttribute("href");
  if (hash?.startsWith("#") && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
    if (anchor.classList.contains("skip")) {
      event.preventDefault();
      main.focus();
      return;
    }
    event.preventDefault();
    const fromSearch = search.open;
    if (fromSearch) {
      search.close();
      closeZoom();
    }
    const stayingInPlace = !!anchor.closest(".board,.toc");
    if (hash !== location.hash) history.pushState(null, "", hash);
    render({ reset: !stayingInPlace, focus: fromSearch });
    return;
  }
  const summary = event.target.closest(".model summary");
  if (summary && section === "models" && !summary.parentElement.open) {
    main.querySelectorAll(".model[open]").forEach((other) => {
      if (other !== summary.parentElement) other.open = false;
    });
  }
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.mode) {
    view = button.dataset.mode;
    render({ switching: true });
    main.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  } else if (button.dataset.filter) {
    if (button.dataset.filter === filter) return;
    filter = button.dataset.filter;
    history.pushState(null, "", modelHash("", filter));
    render();
    main.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  } else if (button.id === "expand") {
    if (document.body.classList.contains("zoom")) closeZoom();
    else {
      document.body.classList.add("zoom");
      setOutsideInert(true);
      button.setAttribute("aria-label", "Свернуть схему");
      button.innerHTML = icon("shrink", 18);
    }
  }
});
// Preserve a link to the most recently opened model or command, also on reload.
main.addEventListener(
  "toggle",
  (event) => {
    const el = event.target;
    const id = el.dataset.agent || el.dataset.command;
    if (!id || !el.isConnected) return;
    if (el.dataset.agent) {
      if (section !== "models" || !/^#models(?:[/?]|$)/.test(location.hash)) return;
      const route = readModelRoute();
      if (route.id !== active || route.filter !== filter) return;
      if (el.open) {
        main.querySelectorAll(".model[open]").forEach((other) => {
          if (other !== el) other.open = false;
        });
        active = id;
      } else {
        if (id !== active) return;
        active = "";
      }
      history.replaceState(null, "", modelHash(active, filter));
      return;
    }
    if (section !== "commands" || !location.hash.startsWith("#commands")) return;
    const routeId = decodeHash(location.hash.slice(1).split("/")[1] || "");
    if (routeId !== active || (!el.open && id !== active)) return;
    active = el.open ? id : "";
    history.replaceState(null, "", "#commands" + (active ? "/" + encodeURIComponent(active) : ""));
  },
  true,
);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault();
    if (search.open) search.close();
    else closeZoom();
    return;
  }
  if ((e.metaKey || e.ctrlKey) && e.code === "KeyK") {
    e.preventDefault();
    if (search.open) search.close();
    else $("#find").click();
  }
  if (
    !search.open &&
    !e.altKey &&
    !e.metaKey &&
    e.target.closest(".board") &&
    ["ArrowLeft", "ArrowRight"].includes(e.key)
  ) {
    e.preventDefault();
    main.querySelectorAll(".pager a")[Number(e.key === "ArrowRight")].click();
  }
});
small.onchange = () => {
  if ($(".drawing")) $(".drawing").outerHTML = diagram(active, small.matches);
};
window.onhashchange = () => render();
render();
