"use strict";

// Separate time-to-acceptance observations from model generation benchmarks.
const trialLabels = {
  solo: ["Одна Astra", "Вся утилита в одном дереве"],
  adaptive: ["Автовыбор", "Модели выбрал оркестратор"],
  four: ["Четыре сразу", "Каждой модели по модулю"],
  serial: ["По очереди", "Те же роли с зависимостями"],
};
const trialRoles = {
  single: "Код и тесты",
  sweep: "Интервалы",
  ledger: "Счётчики",
  report: "Отчёт и CLI",
  tests: "Тесты",
};
const trialOrder = Object.keys(trialRoles);

function trialProfile(agent) {
  const { date, runs } = skill.parallelism;
  const rows = Object.entries(runs).flatMap(([id, run]) =>
    run.timeline.filter((job) => job.agent === agent).map((job) => ({ id, ...job })),
  );
  if (!rows.length) return "";
  const label = new Date(date).toLocaleDateString("ru-RU", { timeZone: "UTC" });
  const note = {
    codex: `Весь проект у одного воркера приняли за ${sTime(runs.solo.wall_s)}. В двух других запусках Astra отвечала только за расчёт интервалов.`,
    cursor: "Понадобились две отдельные доработки. Подтверждена настройка запуска Cursor, модель ответа неизвестна.",
    kimi: "Во всех трёх запусках Kimi отвечала за один и тот же модуль учёта расхода. Модель подтверждена по журналу.",
    opencode2: "В параллельной четвёрке ответ прервался по лимиту. Время включает продолжение в том же задании.",
  };
  return `<section class="model-trial">
    <h3>Консольная утилита · ${label}</h3>
    <p>От отправки до первого отчёта Orca. Один запуск каждого варианта.</p>
    <div class="field-list">${rows.map((row) => `<div><span>${trialLabels[row.id][0]} · ${trialRoles[row.block]}</span><b>${sTime(row.execution_s)}</b></div>`).join("")}</div>
    <p>${note[agent]}</p>
    ${link("Сравнить время до приёмки", "study/parallelism")}
  </section>`;
}

function trialBar(row, run) {
  const { start_s, end_s, approved_s, agent, block } = row;
  const area = (from, to) => `left:${(100 * from) / run.wall_s}%;width:${(100 * (to - from)) / run.wall_s}%`;
  const fix = run.followups.find((f) => f.block === block);
  const stop = run.interruptions.find((f) => f.block === block);
  const [name, , symbol] = studyAgents[agent];
  const label = name + (row.proof === "launch" ? " *" : "");
  return `<div class="trial-lane">
    <a href="#models/${agent}">${icon(symbol, 17)}${label}</a>
    <span class="trial-role">${trialRoles[block]}</span>
    <span class="trial-line" aria-hidden="true">
      <i class="trial-job" style="${area(start_s, end_s)}"></i>
      ${fix ? `<i class="trial-fix" style="${area(fix.start_s, fix.end_s)}"></i>` : ""}
      ${stop ? `<i class="trial-stop" style="left:${(100 * stop.observed_s) / run.wall_s}%"></i>` : ""}
      <i class="trial-accepted" style="left:${(100 * approved_s) / run.wall_s}%"></i>
    </span>
    <span class="trial-result"><b>${sNum(start_s)}–${sTime(end_s)}</b>
       Принято к ${sTime(approved_s)}</span>
  </div>`;
}

function trialDetail(id) {
  const { runs, checks } = skill.parallelism;
  const run = runs[id];
  const rows = [...run.timeline].sort((a, b) => trialOrder.indexOf(a.block) - trialOrder.indexOf(b.block));
  const explanation = {
    solo: "Astra написала все четыре файла. Координатор проверил решение целиком и принял его с первой попытки.",
    adaptive:
      "Координатор выделил четыре блока. Оркестратор дважды выбрал Cursor, поручил учёт расхода Kimi, а тесты — Qwen. При равных оценках времени на выбор повлияло предупреждение о быстром расходе недельной квоты Codex.",
    four: "Координатор закрепил каждую роль за отдельной моделью. Qwen пришлось продолжить работу после двух автоматических продлений ответа в OpenCode 2.",
    serial:
      "Роли те же, что при запуске четырёх моделей сразу. Координатор запускал следующий блок только после приёмки предыдущего. Каждый исполнитель получил исходное задание и отдельное дерево.",
  };
  const corrections = run.followups
    .map(
      (f) =>
        `<p><b>${trialRoles[f.block]} · ${sNum(f.start_s)}–${sTime(f.end_s)}.</b> ${f.block === "sweep" ? "Cursor исправил округление и обработку некорректного статуса." : "Cursor исправил округление исходных значений расхода в Markdown."}</p>`,
    )
    .join("");
  const incidents = run.interruptions
    .map(
      (f) =>
        `<p><b>Остановка · около ${sTime(f.observed_s)}.</b> На лимите вывода генерация уже заняла ${sTime(f.stream_s)}. После подсказки писать по частям Qwen закончила тесты. Время учтено полностью.</p>`,
    )
    .join("");
  return `<div class="trial-caption"><h3>${trialLabels[id][0]}</h3><span>План ${sTime(run.expected_s)} · факт <b>${sTime(run.wall_s)}</b></span></div>
      <p>${explanation[id]}</p>
      <div class="trial-lanes">${rows.map((row) => trialBar(row, run)).join("")}</div>
      <div class="trial-key">
        <span>До первого отчёта</span>
        ${corrections ? '<span class="key-fix">Исправление</span>' : ""}
        ${incidents ? '<span class="key-stop">Лимит вывода</span>' : ""}
        <span class="key-accept">Блок принят</span>
      </div>
      <div class="trial-metrics">
        <div><small>Пик исполнителей</small><b>${run.peak}</b></div>
        <div><small>Вместе работали</small><b>${sTime(run.parallel_s)}</b></div>
        <div><small>Последний отчёт</small><b>${sTime(run.last_report_s)}</b></div>
        <div><small>После отчёта</small><b>ещё ${sTime(run.wall_s - run.last_report_s)}</b></div>
      </div>
      <div class="trial-notes">${corrections}${incidents}
      ${run.qwen ? `<p><b>Qwen4 Think.</b> В среднем ${sNum(run.qwen.stream_tps)} ток/с при генерации с учётом рассуждений. От отправки до отчёта прошло ${sTime(run.qwen.execution_s)}.</p>` : ""}
      <p><b>Приёмка${run.first_pass ? " с первой попытки" : " после доработки"}.</b> Пройдено ${checks} из ${checks} проверок. Авторских тестов — ${run.authors_tests}. Они обнаружили ${run.detected} из ${run.total} внесённых ошибок.</p>
      <p class="trial-real"><b>Два реальных дефекта.</b> Ошибку в расчёте времени тесты ${run.caught_timing ? "нашли" : "пропустили"}, потерю точности в Markdown — ${run.caught_markdown ? "нашли" : "пропустили"}. Независимая проверка координатора выявила оба дефекта.</p>
      ${rows.some((x) => x.proof === "launch") ? "<p>* Для Cursor подтверждён запуск с настройкой Composer 2.5. Ответ провайдера не подтверждает фактическую модель.</p>" : ""}</div>`;
}

function showTrial(button) {
  for (const other of main.querySelectorAll("[data-trial]"))
    other.setAttribute("aria-pressed", String(button === other));
  document.getElementById("trial-detail").innerHTML = trialDetail(button.dataset.trial);
}

function trialPicker(runs) {
  const max = Math.max(...Object.values(runs).map((r) => r.wall_s));
  return Object.entries(trialLabels)
    .map(([key, [name, subtitle]]) => {
      const time = runs[key].wall_s;
      return `<button type="button" data-trial="${key}" aria-pressed="${key === "adaptive"}" aria-controls="trial-detail">
      <span><b>${name}</b><small>${subtitle}</small></span>
      <span class="trial-track" aria-hidden="true"><i style="width:${(100 * time) / max}%"></i></span>
      <span class="trial-duration"><b>${sTime(time)}</b><small>${key === "solo" ? "Базовый срок" : sNum(time / runs.solo.wall_s) + "× по времени"}</small></span>
    </button>`;
    })
    .join("");
}

function trialModules(run) {
  return Math.max(...run.timeline.filter((r) => r.block !== "tests").map((r) => r.approved_s));
}

function parallelStudy() {
  const { runs } = skill.parallelism;
  const { solo, adaptive, four, serial } = runs;
  const core = trialModules(four);
  const coreSerial = trialModules(serial);
  const delta = (a, b) => sNum((100 * Math.abs(a - b)) / b) + " % " + (a > b ? "дольше" : "быстрее");
  return `<section class="study-panel trial" aria-labelledby="trial-title">
    <div class="study-head"><h2 id="trial-title">Кто быстрее сдал утилиту</h2></div>
    <p class="study-hint">Четыре сборки на Python. Каждая читает два отчёта Orca и сравнивает сроки, одновременную работу и расход. Выберите строку, чтобы увидеть исполнителей.</p>
    <div class="trial-pick" role="group" aria-label="Время от старта плана до приёмки">${trialPicker(runs)}</div>
    <div class="trial-detail" id="trial-detail" aria-live="polite" aria-atomic="true">${trialDetail("adaptive")}</div>
    <p class="study-tail">Сверху все четыре срока даны в одном масштабе. Внизу шкала в секундах от начала выбранного запуска до итоговой проверки. Время совместной работы учитывает пересечение двух и более первичных заданий. Доработки показаны отдельно.</p>
    </section>
    <div class="study-notes">
    ${studyNote("Один автор или автовыбор", `У Astra весь путь занял ${sTime(solo.wall_s)}. В режиме автовыбора команда закончила за ${sTime(adaptive.wall_s)} — на ${sTime(adaptive.wall_s - solo.wall_s)} дольше. Даже без тестов последние правки кода приняли только к ${sTime(trialModules(adaptive))}. Для небольшой связанной задачи разумно начать с одного автора.`, link("Как выбрать стратегию", "strategies"))}
    ${studyNote("Что успели параллельно", `Три модуля без авторских тестов приняли к ${sTime(core)} при одновременном старте и к ${sTime(coreSerial)} по очереди. На этом этапе параллельная группа справилась на ${delta(core, coreSerial)}. Весь проект занял ${sTime(four.wall_s)} и ${sTime(serial.wall_s)} соответственно. Из-за остановки Qwen в параллельном запуске окончание всех работ пришлось ждать на ${sTime(four.wall_s - serial.wall_s)} дольше.`, link("Как открываются зависимости", "team/parallel"))}
    ${studyNote("Как изменился выбор", `Оба параллельных плана получили оценку ${sTime(four.expected_s)}. Разброс времени Qwen изменил срок сдачи. Теперь скилл отдельно показывает самый короткий прогноз и рекомендацию. В v2 даже при экономии квоты важны связь между частями и опыт проекта. Эти замеры относятся к прежней версии и не измеряют экономию токенов в assist.`, link("Что влияет на выбор", "team/balanced"))}
    ${studyNote("Что проверяет координатор", "При переносе каждого блока проверяют его результат. Перед общей сдачей можно отдельно проверить сохранность исходных чисел, обработку неверных типов и совместную работу модулей. Ошибка останавливает приёмку.", link("Независимые проверки", "commands/team%20finish"))}
    ${studyNote("Проверка на других задачах", `В отдельной серии сравнили Codex с автовыбором на четырёх заданиях. В ${skill.paired.codex_faster} из ${skill.paired.pairs} пар один Codex дошёл до приёмки раньше. В этом сравнении учитывали и подготовку запуска.`, link("Время и качество первых версий", "study/outcomes"))}
    ${studyNote("Границы сравнения", "На каждый вариант пришёлся один запуск. Порядок фиксирован. Менялись длительность генерации, правки и время реакции координатора. Даже при одинаковых ролях нельзя приписать всю разницу параллелизму. Доля подписки на каждое задание неизвестна. В основную калибровку эти данные не входят.", link("Другой опыт с командами", "study/teams"))}
    </div>`;
}
