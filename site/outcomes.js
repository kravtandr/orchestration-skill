"use strict";

// The crossover changes both the models and the division of work. Keep its
// preparation-to-acceptance times out of the other experiment's timeline.
const pairedCases = {
  usage: {
    name: "Python CLI",
    task: "Сводка расходов",
    team: "Один Cursor",
    finding:
      "В Python 3.12 оба автора прошли все проверки. В целевой версии 3.9.6 один символ возврата каретки разрывал строку TSV у Cursor. Ошибку нашли после приёмки и сохранили исходную оценку.",
  },
  widgets: {
    name: "JavaScript",
    task: "Три модуля",
    team: "Cursor, Kimi и Qwen",
    finding:
      "Обе первые версии Qwen принимали дробное значение. Координатор уточнил требование для каждого из четырёх числовых полей. После исправления обе сборки прошли все проверки.",
  },
  sql: {
    name: "SQLite",
    task: "Три запроса",
    team: "Cursor, Kimi и Qwen",
    finding:
      "Код прошёл все функциональные проверки. Позже на 2 000 интервалов один запрос Qwen занял 418,2 мс, другой 3,7 мс. Эта проверка масштаба не меняет оценку или время разработки.",
  },
  tests: {
    name: "Регрессии",
    task: "Поиск дефектов",
    team: "Два блока Kimi и один Qwen",
    finding:
      "Тесты всех авторов прошли на исходном коде. Затем по очереди внесли 36 ошибок. Оба набора команды пропустили ошибки в округлении, выборе длинной цепочки и порядке равных задач.",
  },
};
const pairedParts = {
  whole: "вся задача",
  sweep: "интервалы",
  search: "поиск",
  retention: "прогноз",
  sessions: "сессии",
  cost: "начисления",
  outages: "простои",
  forecast: "прогноз",
  metrics: "метрики",
  timeline: "планирование",
};

function pairedProfile(agent) {
  const data = skill.paired;
  const profile = data.profiles[agent];
  if (!profile) return "";
  const rows = Object.entries(profile.execution_s).flatMap(([key, parts]) =>
    Object.entries(parts).map(
      ([part, times]) => `<div>
      <span>${pairedCases[key].name} · ${pairedParts[part]}</span>
      <b>${sTime(times[0])}</b><b>${sTime(times[1])}</b></div>`,
    ),
  );
  const note = {
    codex: `В каждой паре Codex выполнял задачу целиком. Его тесты обнаружили ${data.cases.tests.codex.first.join(" и ")} из ${data.cases.tests.total} внесённых ошибок в двух повторах.`,
    cursor: `Обе версии утилиты прошли по ${data.cases.usage.balanced.first[0]} из ${data.cases.usage.total} проверок на целевом Python 3.9.6. Для Composer 2.5 подтверждена только настройка запуска.`,
    kimi: "В обеих сборках SQL запрос начислений прошёл проверку порядка ревизий. У Highspeed расход квоты ×2.",
    opencode2:
      "Прогноз на JavaScript потребовал уточнения в обоих повторах. Скорость генерации не предсказывает срок сдачи тестов.",
  };
  const date = new Date(data.date).toLocaleDateString("ru-RU", { timeZone: "UTC" });
  return `<section class="model-paired">
    <h3>Парные замеры · ${date}</h3>
    <p>От отправки блока до первого отчёта. Исправления и приёмка идут отдельно.</p>
    <div class="field-list"><div><span>Работа</span><b>1-й раз</b><b>2-й раз</b></div>${rows.join("")}</div>
    <p>${note[agent]} ${profile.proof === "verified" ? "Модель подтверждена по журналу сессии." : ""}</p>
    ${link("Время и качество всей задачи", "study/outcomes")}
  </section>`;
}

function pairedComparison(id, row, scale) {
  const info = pairedCases[id];
  const { codex, balanced, total, control } = row;
  const duration = (sample) => `<span class="pair-time">
    <span class="pair-track" aria-hidden="true"><i style="width:${(sample.mean_s * 100) / scale}%"></i></span>
    <b>${sTime(sample.mean_s)}</b></span>`;
  const quality = (sample) =>
    `<span class="pair-quality">${sample.first
      .map(
        (value, i) =>
          `<span class="pair-score"><small>${i + 1}-й</small>
      <span class="pair-track" aria-hidden="true"><i style="width:${(value * 100) / total}%"></i></span>
      <b>${value}/${total}</b></span>`,
      )
      .join("")}</span>`;
  const series = (label, sample) => `<span class="pair-series">
    <span>${label}</span>${duration(sample)}${quality(sample)}</span>`;
  const change = 100 * (balanced.mean_s / codex.mean_s - 1);
  const progress = (sample, i) => {
    const first = sample.first[i],
      last = sample.final[i];
    return first === last ? `${first}/${total}` : `${first}/${total} → ${last}/${total}`;
  };
  const repeats = [0, 1]
    .map(
      (i) => `<div class="pair-repeat">
    <h4>Повтор ${i + 1}</h4>
    <div class="pair-grid">
      <span>Этап</span><b>Codex</b><b>Автовыбор</b>
      <span>Все отчёты</span><span>${sTime(codex.reports_s[i])}</span><span>${sTime(balanced.reports_s[i])}</span>
      <span>Приёмка</span><span>${sTime(codex.wall_s[i])}</span><span>${sTime(balanced.wall_s[i])}</span>
      <span>${row.unit === "mutants" ? "Найдено" : "Пройдено"}</span><span>${progress(codex, i)}</span><span>${progress(balanced, i)}</span>
    </div>
  </div>`,
    )
    .join("");
  const extra = control
    ? `<p class="pair-control"><b>Отдельный контроль.</b> ${studyAgents[control.agent][0]} выполнил всю задачу за ${sTime(control.mean_s)}. Результат ${progress(control, 0)}. Этот запуск исключён из пар.</p>`
    : "";
  return `<details class="paired-case" data-case="${id}">
    <summary>
      <span class="pair-task"><b>${info.name}</b><small>${info.task}</small></span>
      <span class="pair-data">${series("Codex", codex)}${series("Автовыбор", balanced)}</span>
      <span class="pair-delta"><span class="pair-time">+${sNum(change)} %</span>
        <span class="pair-quality">${row.unit === "mutants" ? "Дефекты" : "Проверки"}</span></span>
      ${icon("down", 18)}
    </summary>
    <div class="pair-more">
      <p><strong>Автовыбор · ${info.team}.</strong> ${info.finding}</p>
      <div class="pair-repeats">${repeats}</div>
      ${extra}
    </div>
  </details>`;
}

function pairedStudy() {
  const data = skill.paired;
  const scale = Math.max(...Object.values(data.cases).flatMap((r) => [r.codex.mean_s, r.balanced.mean_s]));
  const differences = Object.values(data.cases).flatMap(({ codex, balanced }) =>
    codex.first.map((score, index) => score - balanced.first[index]),
  );
  const elapsed = (n) => Math.floor(Math.round(n) / 60) + " мин " + (Math.round(n) % 60) + " с";
  return `<section class="study-panel paired" data-view="time" aria-labelledby="paired-title">
    <div class="study-head"><h2 id="paired-title"><span class="pair-time">Один Codex был быстрее в ${data.codex_faster} из ${data.pairs} пар</span><span class="pair-quality">Качество с первой попытки</span></h2>
      <div class="switch" role="group" aria-label="Что сравнивать">
        <button data-paired="time" aria-pressed="true" aria-controls="paired-rows">Время</button>
        <button data-paired="quality" aria-pressed="false" aria-controls="paired-rows">Качество</button>
      </div>
    </div>
    <p class="study-hint" aria-live="polite">
      <span class="pair-time">Сравниваем с автовыбором до обновления. Время от подготовки до приёмки усреднено за два повтора. Справа указан рост времени.</span>
      <span class="pair-quality">Первая версия в каждом повторе у Codex и прежнего автовыбора. Считаем пройденные проверки, для регрессий — найденные дефекты.</span>
      Раскройте строку, чтобы увидеть детали.</p>
    <div id="paired-rows">${Object.entries(data.cases)
      .map(([id, row]) => pairedComparison(id, row, scale))
      .join("")}</div>
    <div class="pair-total pair-time">
      <div><span>Один Codex</span><strong>${elapsed(data.total_s.codex)}</strong></div>
      <div><span>Автовыбор</span><strong>${elapsed(data.total_s.balanced)}</strong></div>
      <div><span>Разница во времени</span><strong>+${sNum(data.extra_pct)} %</strong></div>
      <p>Сумма по ${data.pairs} запускам каждого варианта с учётом исправлений и проверки в родительском проекте.</p>
    </div>
    <div class="pair-total pair-quality">
      <div><span>Впереди Codex</span><strong>${differences.filter((d) => d > 0).length} из ${data.pairs}</strong></div>
      <div><span>Поровну</span><strong>${differences.filter((d) => !d).length} из ${data.pairs}</strong></div>
      <div><span>Впереди автовыбор</span><strong>${differences.filter((d) => d < 0).length} из ${data.pairs}</strong></div>
      <p>В каждой паре сравниваем результаты одной задачи до доработок. Баллы разных задач считаются отдельно.</p>
    </div>
    </section>
    <div class="study-notes">
      ${studyNote("Как изменился выбор", `На исходных оценках при четырёх доступных маршрутах balanced и speed в v2 выбрали одного Codex во всех четырёх задачах. При quota утилита досталась Kimi, остальные задания разделились. Это пересчёт планов без новых запусков моделей, не замер v2.`, link("Три приоритета", "team/balanced"))}
      ${studyNote("Когда выгодно разделение", `Сначала оценивают время одного автора. Для небольшой реализации ориентир по умолчанию составляет ${skill.defaults.short_work_s} с. Разделение ради скорости должно окупить дополнительную передачу и сохранить выигрыш с учётом задержек в истории проекта.`, link("Как сравнивать сроки", "resources/choice"))}
      ${studyNote("Кого сравнивали", `Один воркер Codex с GPT-6.3 Astra medium выполнял все файлы. Режим balanced версии <code>${data.commit.slice(0, 8)}</code> выбирал одного или нескольких авторов. Менялись и модели, и распределение работы. Самостоятельную работу координатора не измеряли.`, link("Как устроена команда", "team/parallel"))}
      ${studyNote("Кто выполнял задания", `В режиме автовыбора Kimi получила ${data.assignments.kimi} блоков, Cursor и Qwen — по ${data.assignments.cursor}. Обе доработки в этих парах выполнила Qwen. Координатор остался в Codex. По числу заданий нельзя определить экономию денег или токенов.`, link("Когда беречь квоту Codex", "team/quota"))}
      ${studyNote("Что входит во время", `В ${data.codex_before_reports} из ${data.pairs} пар один Codex прошёл приёмку ещё до того, как при автовыборе пришли все первичные отчёты. В обоих вариантах таймер включал подготовку и проверку в родительской копии. В предыдущем опыте на одной утилите отсчёт начинался со старта плана.`, link("Отдельный опыт с утилитой", "study/parallelism"))}
      ${studyNote("Границы вывода", `Четыре задания повторили на одном компьютере. Во втором круге порядок поменяли. Ещё ${data.controls} запуска с другими одиночными авторами показаны отдельно. Длинные проекты в эту серию не входили. Для Cursor подтверждена настройка запуска, для остальных трёх моделей — журнал сессии.`, link("Как устроена приёмка", "resources/worktrees"))}
    </div>`;
}

function showPaired(button) {
  const panel = button.closest(".paired");
  panel.dataset.view = button.dataset.paired;
  for (const other of panel.querySelectorAll("[data-paired]"))
    other.setAttribute("aria-pressed", String(button === other));
}
