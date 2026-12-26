"use strict";

// The diagram describes ownership and order, never fabricated durations or a live queue.
const teamPlans = {
  solo: {
    name: "Один автор",
    title: "Координатор делает всё сам",
    icon: "user",
    when: "Изменения зависят друг от друга или задачу быстрее решить, чем объяснить.",
    lanes: [["user", "Координатор", "Код и тесты"]],
    start: "Задача",
    end: "Проверка",
    why: "Координатор называет срок всей работы в solo_s. Скилл добавляет общую проверку. Без такой оценки он складывает сроки блоков. При обязательном независимом ревью этот план недоступен.",
    link: ["Когда работать одному", "strategies/solo"],
  },
  tests: {
    name: "Код и тесты",
    title: "Проверки готовятся параллельно",
    icon: "shield",
    when: "Ожидаемое поведение уже определено. Тесты можно написать до завершения реализации.",
    lanes: [
      ["user", "Координатор", "Реализация"],
      ["shield", "Исполнитель", "Независимые тесты"],
    ],
    start: "Условия",
    end: "Общий тест",
    why: "Пока координатор пишет код, Qwen может готовить тесты небольшими частями. При малом запасе до переноса планировщик сравнит срок с доступной заменой. Все обязательные тесты должны пройти на собранном проекте.",
    link: ["Как проверяют исправления", "overview/review"],
  },
  parallel: {
    name: "Несколько авторов",
    title: "Независимые части идут одновременно",
    icon: "split",
    when: "У частей разные файлы и заранее согласованные интерфейсы. Каждый может начать без результата соседа.",
    lanes: [
      ["layers", "Координатор", "Основная логика"],
      ["branch", "Воркер", "Отдельный модуль"],
      ["shield", "Воркер", "Тесты"],
    ],
    start: "Контракт",
    end: "Сборка",
    why: "Срок определяет самая длинная цепочка с учётом запуска, переноса и проверки. Каждому автору нужен свой набор файлов. Зависимые задачи открываются после приёмки.",
    link: ["Как устроены рабочие деревья", "orca/child"],
  },
  research: {
    name: "Исследование",
    title: "Сначала снять неопределённость",
    icon: "search",
    when: "Есть независимые вопросы, ответы на которые способны изменить способ решения.",
    lanes: [
      ["search", "Исследователь", "Причина сбоя"],
      ["file", "Исследователь", "Связи в коде"],
    ],
    start: "Вопросы",
    end: "Решение",
    why: "Агенты возвращают факты и способы проверки. Координатор сопоставляет результаты. Для работы только с текстом подходит локальная Qwen, а для изучения проекта — отдельная сессия чтения.",
    link: ["Передать текст локальной Qwen", "orca/ask"],
  },
  review: {
    name: "Второе мнение",
    title: "Независимый взгляд на готовый код",
    icon: "target",
    when: "Вероятная цена пропущенной ошибки оправдывает ещё одну проверку.",
    lanes: [["search", "Ревьюер", "Ищет ошибки"]],
    start: "Готовый код",
    end: "Проверка",
    why: "Ревьюер получает цель и результат без объяснений автора. Координатор проверяет замечания на текущей версии. При обязательном ревью задаются зависимости от всех блоков с правками.",
    link: ["Почему нужен отдельный ревьюер", "strategies/review"],
  },
};

const teamPriorities = {
  balanced: {
    name: "Баланс",
    heading: "Сначала оценить задачу целиком",
    text: `Обычную задачу координатор решает сам без плана. Для небольшой реализации без истории запас на разделение плавно убывает после ориентира ${defaults.short_work_s} с. Это не измеренная граница ускорения.`,
    detail: "Сравни ожидаемый выигрыш с required_gain_s. Это наибольший из трёх запасов: дополнительная передача, задержка до P80 и поправка при нехватке данных. При двух файлах доступный координатор тоже участвует в выборе.",
    link: ["Когда оставить работу себе", "strategies/solo"],
  },
  speed: {
    name: "Скорость",
    heading: "Сократить время до сдачи",
    text: "Скилл ищет короткий путь до приёмки. Допускается положительный остаток внутри резерва. Исчерпанную квоту, запрет на передачу данных и требования проверки обходить нельзя. Срочность включает этот режим.",
    detail: "При известной оценке целого и независимых частях без зависимостей с внешней проверкой запас на нехватку истории уменьшается на четверть. Для critical скидки нет. Передача и P80 не меняются. Дополнительного поиска фоновой работы для Qwen нет.",
    link: ["Как сравниваются исполнители", "resources/choice"],
  },
  quota: {
    name: "Квоты",
    heading: "Сохранить запас подписок",
    text: "При равном качестве и прогнозе сначала учитывается нагрузка на дефицитные подписки. При равной нагрузке и трёх полных замерах каждого варианта сравниваются медианы входа без кэша плюс выхода координатора и нелокальных исполнителей. Затем учитываются Codex, время координатора и другие подписки. Более долгий план не получает преимущества за экономию.",
    detail: "Фоновая Qwen может заменить подписку, если укладывается в срок даже с дополнительной задержкой. Число назначений не измеряет расход токенов. Проценты разных подписок не складываются.",
    link: ["Как учитываются окна подписок", "resources/quota"],
  },
};

function priorityPanel(selected, plan) {
  const current = teamPriorities[selected];
  const suffix = plan === "parallel" ? "" : "?plan=" + plan;
  const controls = skill.team.priorities.map((key) =>
    `<a href="#team/${key}${suffix}" ${selected === key ? 'aria-current="true"' : ""}>${teamPriorities[key].name}</a>`,
  ).join("");
  return `<section class="team-policy" aria-labelledby="priority-title">
    <div class="priority-head"><h2 id="priority-title">Что влияет на выбор</h2>
      <div role="navigation" class="priority-switch" aria-label="Приоритет планирования">${controls}</div>
    </div>
    <div class="priority-body" aria-live="polite" aria-atomic="true">
      <div><h3>${current.heading}</h3><p>${current.text}</p></div>
      <div><code>--priority ${selected}</code><p>${current.detail}</p>${link(...current.link)}</div>
    </div>
    <p class="priority-foot">Переключатель не меняет настройки Orca. Приоритет задают в ${link("recommend", "commands/recommend")}, ${link("status", "commands/status")} или в поле <code>priority</code> плана. ${link("Изучить парные замеры", "study/outcomes")}</p>
  </section>`;
}

function deliveryEvidence() {
  const { solo, adaptive } = skill.parallelism.runs;
  const max = Math.max(solo.wall_s, solo.expected_s, adaptive.wall_s, adaptive.expected_s);
  const duration = (seconds) => seconds.toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + " с";
  const pair = (label, run) => `<div class="estimate-pair"><h3>${label}</h3>
    ${[["Прогноз", run.expected_s], ["Факт", run.wall_s]].map(([name, seconds]) =>
      `<div class="estimate-row"><span>${name}</span>
      <span class="estimate-track" aria-hidden="true"><i style="width:${(100 * seconds) / max}%"></i></span>
      <b>${duration(seconds)}</b></div>`).join("")}
    </div>`;
  return `<section class="team-evidence delivery-study">
    <div><h2>Почему прогноз подвёл</h2>
      <p>Для консольной утилиты команда казалась быстрее. После исправлений и общей проверки один воркер Astra опередил её на <strong>${duration(adaptive.wall_s - solo.wall_s)}</strong>. У каждого варианта был один запуск.</p>
      <p>Здесь Astra получила все файлы в одном дочернем дереве. Чтобы сравнить такой вариант с командой, координатор передаёт <code>--single-file</code> в ${link("team plan", "commands/team%20plan")}. Режим <code>solo</code> оставляет работу в главном чате.</p>
      ${link("Разобрать четыре запуска", "study/parallelism")}
    </div>
    <div class="estimate-chart" role="group" aria-label="Прогноз и факт до приёмки в одном масштабе">
      ${pair("Один воркер Astra", solo)}${pair("Команда с автовыбором", adaptive)}
    </div>
  </section>`;
}

const teamModes = {
  coordinator: [
    "layers",
    "Координатор",
    "Работает в главном чате, выбирает план и отвечает за итог. Его собственная задача может идти одновременно с работой исполнителей.",
    "team done",
  ],
  worker: [
    "chat",
    "Чат в Orca",
    "Видимый воркер изучает проект в общей папке и возвращает отчёт. В командном плане этот режим предназначен для чтения.",
    "record",
  ],
  child: [
    "branch",
    "Дочернее дерево",
    "Воркер меняет файлы в отдельной копии от HEAD. Перед переносом можно включить замер через team integrate. Координатор переносит правки и проверяет их в основном проекте. После приёмки скилл удаляет свободное дерево, сохраняя ветку.",
    "accept",
  ],
  native: [
    "users",
    "Субагент Codex",
    "Внутри Codex координатор вызывает доступный в чате инструмент. Субагент получает отдельное поручение на чтение без дальнейшей делегации. У него нет собственного Dispatch в Orca или отдельного дерева. Запуск подтверждает координатор.",
    "team done",
  ],
  ask: [
    "cpu",
    "Локальная Qwen",
    "Получает текст и выбранные файлы без инструментов. Ответ возвращается напрямую. Нового воркера в панели Orca не появится.",
    "ask",
  ],
};

function teamGraph(plan) {
  const group = plan.lanes
    .map(([symbol, who, task]) => `<li>${tile(symbol)}<div><small>${who}</small><b>${task}</b></div></li>`)
    .join("");
  return `<div class="team-graph" role="group" aria-label="Порядок работы">
    <span class="team-edge">${icon("file", 20)}${plan.start}</span>
    <ul class="team-lanes">${group}</ul>
    <span class="team-edge team-end">${icon("check", 21)}${plan.end}</span>
  </div>`;
}

function teamPage(id) {
  const mode = Object.hasOwn(teamModes, id) ? id : null;
  const priority = Object.hasOwn(teamPriorities, id) ? id : null;
  if (mode || priority) {
    const requested = new URLSearchParams(location.hash.split("?")[1]).get("plan");
    id = Object.hasOwn(teamPlans, requested) ? requested : "parallel";
  }
  const plan = teamPlans[id];
  const choices = Object.keys(skill.team.plans)
    .map(
      (key, i) =>
        `<a href="#team/${key}" ${key === id ? 'aria-current="true"' : ""}><span>${"ABCDE"[i]}</span>${teamPlans[key].name}${icon("right", 16)}</a>`,
    )
    .join("");
  const { solo, pair } = skill.study.comparisons;
  const elapsed = (s) => s.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const modes = skill.team.modes
    .map((key) => {
      const [image, name, description, command] = teamModes[key];
      return `<details class="team-mode" data-mode-name="${key}" ${mode === key ? "open" : ""}><summary>${icon(image)}<b>${name}</b><code>${key}</code>${icon("down", 16)}</summary>
    <p>${description} ${key === "child" ? link("team integrate", "commands/team%20integrate") : ""} ${link(command, "commands/" + encodeURIComponent(command))}</p></details>`;
    })
    .join("");
  return `${intro()}
  <section class="team-stage">
    <div class="team-switch" role="navigation" aria-label="Пять планов работы">${choices}</div>
    <article class="team-article" aria-live="polite">
      <h2>${plan.title}</h2><p>${plan.when}</p>
      ${teamGraph(plan)}
      <p>${plan.why}</p>${link(...plan.link)}
    </article>
  </section>
  ${priorityPanel(priority || "balanced", id)}
  ${deliveryEvidence()}
  <section class="team-evidence">
    <div><h2>Когда пара ждёт одного</h2>
      <p>В другом опыте на приложении из пяти файлов все три раза дольше всего занимал интерфейс. Заметного выигрыша у пары в этой серии не было. Здесь замер заканчивается на отчёте исполнителя.</p>
      ${link("Сравнить все прогоны", "study/teams")}
    </div>
    <dl><dt>Одна Astra</dt><dd>${elapsed(solo.median_s)} с</dd>
    <dt>Astra и Kimi</dt><dd>${elapsed(pair.median_s)} с</dd>
    <dt>Медиана до отчёта, по ${solo.wall_s.length} запуска</dt></dl>
  </section>
  <div class="team-columns">
    <section><h2>Кто выполняет блок</h2>
    <p>Общего лимита участников нет. Облачные воркеры расходуют квоты своих подписок. Локальная Qwen по умолчанию выполняет до ${defaults.max_local} заданий одновременно. Think и NoThink делят этот предел. Для блока ask можно выбрать алиас через поле qwen. ${link("Как распределяется нагрузка", "resources/load")}</p>
    ${modes}</section>
    <section><h2>Как меняется план</h2>
    <ol class="team-process">
      <li>${link("Сравнить варианты", "commands/team%20plan")}<p>Координатор описывает блоки, файлы и зависимости. Через <code>--single-file</code> он сравнивает команду с одним воркером. Начиная с ${skill.advice.min_history} сопоставимых запусков, он учитывает ошибки прогноза и частоту доработок.</p></li>
      <li>${link("Сохранить план", "commands/team%20start")}<p>Команда <code>team start</code> принимает оба описания и сохраняет выбранный вариант. Поле <code>manifest</code> указывает файл, а <code>strategy</code> — способ работы.</p></li>
      <li>${link("Запустить готовые части", "commands/team%20launch")}<p>Скилл заново проверяет квоты и запускает выбранных воркеров Orca и запросы к Qwen. При блокировке ждёт пересмотра плана. Субагента Codex вызывает координатор через инструмент чата. Свой блок он выполняет сам.</p></li>
      <li>${link("Перераспределить работу", "commands/team%20replan")}<p>После приёмки открываются зависимые блоки. Координатор видит их в <code>team next</code> и может пересмотреть остаток, сохранив уже начатую работу.</p></li>
      <li>${link("Проверить весь проект", "commands/team%20finish")}<p>После приёмки всех частей координатор запускает проверки через <code>--guard</code>. Для <code>critical</code> нужна хотя бы одна отдельная проверка. Затем идёт общая команда после <code>--</code>. При ошибке план остаётся открытым.</p></li>
    </ol></section>
  </div>`;
}
