"use strict";

// Every selectable part has its own URL. These diagrams use only handbook text.
const orcaViews = {
  current: ["Общая папка", "chat"],
  child: ["Дочерние деревья", "branch"],
  ask: ["Запрос к Qwen", "cpu"],
};

const orcaTopics = {
  current: {
    view: "current",
    icon: "users",
    title: "Четыре чата, одна папка",
    words: "иконки иконка значки логотипы моделей панель агентов OpenCode 2 Codex current",
    text: "Три квадрата — чаты OpenCode 2. Последний значок — чат Codex. Нажми на значок, чтобы найти его строку ниже. У каждого чата своя история, а файлы ветки main у всех общие.",
    heading: "Сколько агентов сейчас работает?",
    note: "На этой схеме — ни одного. В трёх чатах агент закончил отвечать, в одном произошла ошибка. Значок показывает приложение. Точную модель можно узнать по журналу сессии.",
    link: ["Как проверить модель", "resources/proof"],
  },
  workspace: {
    view: "current",
    icon: "branch",
    title: "Рабочее пространство",
    words: "workspace воркспейс репозиторий git worktree папка",
    text: "Верхняя строка — название рабочего пространства (workspace) в Orca. Здесь оно открыто для ветки main. Внутри могут быть чаты, терминалы и вкладки браузера.",
    heading: "Где лежат файлы",
    note: "В этом проекте у всех чатов одна рабочая копия Git. Если агент сохранит файл, остальные увидят правку сразу. Два автора могут затереть изменения друг друга.",
    link: ["Как разделить рабочие копии", "orca/child"],
  },
  status: {
    view: "current",
    icon: "alert",
    title: "Красная точка у чата",
    words: "ошибка failed статус статусы галочка жёлтый ждёт ответа индикатор",
    text: "Последний запрос в этой сессии завершился с ошибкой. Точка у верхнего значка и точка рядом со строкой дублируют один сигнал.",
    heading: "Что проверить",
    note: "Открой в Orca чат с точкой и прочитай последнее сообщение. Галочки у соседних чатов означают, что агенты закончили отвечать. Код ещё предстоит проверить.",
    link: ["Что проверяет координатор", "overview/review"],
  },
  session: {
    view: "current",
    icon: "chat",
    title: "Своя история у каждого чата",
    words: "сессия контекст session история переписка OpenCode Qwen",
    text: "Каждая строка Qwen4 Think — отдельный разговор. Новый чат видит те же файлы. История соседнего чата в него автоматически не попадает.",
    heading: "Как передать контекст",
    note: "В поручение стоит включить цель, нужные файлы и критерии проверки. Так агенту не придётся угадывать, о чём уже договорились в другом чате.",
    link: ["Как составить поручение", "commands/dispatch"],
  },
  worker: {
    view: "current",
    icon: "split",
    title: "Как узнать воркера",
    words: "worker воркер исполнитель current dispatch делегирование Task ID worker_done",
    text: "Здесь Codex поручил Qwen подготовить сводку в общей папке (current). Qwen выступила в роли воркера. Строка «Сводка» выглядит как обычный чат.",
    heading: "Как это проверить",
    note: "В поручении воркеру ищи Task ID и Dispatch ID. Первый обозначает само задание, второй — конкретную попытку его выполнить.",
    link: ["Проверить задание по Dispatch ID", "commands/verify"],
  },
  coordinator: {
    view: "current",
    icon: "layers",
    title: "Кто управляет работой",
    words: "координатор оркестратор Codex основной чат",
    text: "Здесь ты общаешься с Codex в основном чате. Он может решить задачу сам или поручить часть работы другому агенту. В этой роли Codex называют координатором.",
    heading: "Кто проверяет результат",
    note: "Воркер отправляет в основной чат сообщение worker_done. Координатор проверяет ответ, тестирует изменения и собирает итог для тебя.",
    link: ["Как выбирают стратегию", "strategies"],
  },
  child: {
    view: "child",
    icon: "branch",
    title: "Дочерние рабочие деревья",
    words: "worktree worktrees ворктри ветки копии new-child Git дерево дочернее",
    text: "Число 2 рядом с main обозначает два дочерних пространства. У каждого своя рабочая папка Git (worktree), своя ветка и свои чаты.",
    heading: "Что меняется при записи",
    note: "Изменения в одном дереве не попадут в соседнее автоматически. У Qwen команда verify может показать, сколько назначенных файлов уже изменилось. Перенос кода и проверка в main остаются за координатором.",
    link: ["Как разделить реализацию", "strategies/parallel"],
  },
  branch: {
    view: "child",
    icon: "file",
    title: "С какой версии начинает воркер",
    words: "HEAD git new-child коммит незакоммиченные изменения общие файлы",
    text: "Для правок наш скилл по умолчанию создаёт дерево от HEAD — последнего коммита текущей ветки. Новая копия не увидит изменения, которые ещё не вошли в коммит.",
    heading: "Как не потерять важные правки",
    note: "Если нужный файл уже изменён у координатора, скилл проверит заявленные пути и остановит запуск. Связанную часть работы можно выполнить в основной папке.",
    link: ["Как запускают воркера", "commands/dispatch"],
  },
  cleanup: {
    view: "child",
    icon: "shield",
    title: "Когда исчезает дочерняя папка",
    words: "удаление очистка worktree принять работу merge слияние accept cleanup доработка владелец Dispatch",
    text: "После отчёта воркера координатор переносит одобренные изменения и запускает итоговый тест в родительской папке через accept.",
    heading: "Что остаётся",
    note: "Если тест прошёл, файлы совпадают и процессы завершены, скилл удаляет рабочую копию и сохраняет ветку. После доработки в той же сессии скилл проверяет всю цепочку владельцев. Если папка занята, координатор позже повторяет проверку через cleanup.",
    link: ["Условия приёмки и очистки", "resources/worktrees"],
  },
  ask: {
    view: "ask",
    icon: "cpu",
    title: "Qwen без отдельного чата",
    words: "изолированный скрытый запрос локальная модель OpenCode CLI ask",
    text: "Координатор вызывает локальную Qwen4 через OpenCode CLI. По умолчанию используется Think. Для NoThink нужна подключённая AI Model Platform. Модель получает текст запроса и содержимое только тех файлов, которые координатор приложил.",
    heading: "Что видно в Orca",
    note: "Ты остаёшься в основном чате. Скилл не создаёт для этого запроса ни воркера Orca, ни новой вкладки, ни рабочей копии.",
    link: ["Как работает команда ask", "commands/ask"],
  },
  reply: {
    view: "ask",
    icon: "chat",
    title: "Что возвращает локальная модель",
    words: "прямой запрос ask инструменты изоляция ответ анализ Qwen",
    text: "В режиме ask координатор ждёт текстовый ответ Qwen. В assist он получает до пяти указаний на строки и сам проверяет их по оригиналу. Инструменты отключены, поэтому она сама не открывает соседние файлы, не меняет код и не запускает тесты.",
    heading: "Когда нужен видимый воркер",
    note: "Если исполнителю нужно самостоятельно изучить проект, координатор может запустить в Orca воркера с заданием только на чтение. Тогда появится отдельная сессия.",
    link: ["Воркер в общей папке", "orca/worker"],
  },
};

function orcaMark(agent) {
  // The marks identify clients. A model is not encoded by the logo.
  const openCode = agent === "opencode2";
  const glyph = openCode
    ? '<path fill="currentColor" fill-rule="evenodd" d="M4 2h16v20H4z M8 6v12h8V6z"/><path fill="currentColor" opacity=".35" d="M8 12h8v6H8z"/>'
    : Array.from(
        { length: 6 },
        (_, i) =>
          `<path transform="rotate(${i * 60} 12 12)" d="M8.6 14V6.9a5.8 5.8 0 0 1 10.85-1.36 M8.6 8.07 14.5 4.7" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/>`,
      ).join("");
  return `<svg viewBox="0 0 24 24" width="21" height="21" role="img" aria-label="${openCode ? "OpenCode 2" : "Codex"}">${glyph}</svg>`;
}

function orcaArrows(outgoing, incoming) {
  return `<div class="orca-arrows">
    <span>${outgoing}<i></i></span><span><i></i>${incoming}</span>
  </div>`;
}

function orcaRoles() {
  return `<div class="orca-roles" role="img" aria-label="Координатор Codex даёт задание воркеру Qwen и получает от него отчёт">
    <div><strong>Codex</strong>Координатор</div>
    ${orcaArrows("Задание", "Отчёт")}
    <div><strong>Qwen</strong>Воркер</div>
  </div>`;
}

function orcaPreview(view, selected) {
  const part = (key, label, markup, style = "") =>
    `<a href="#orca/${key}" class="orca-part ${style}" aria-label="${label}. ${orcaTopics[key].title}"
      ${key === selected ? 'aria-current="true" aria-describedby="orca-description"' : ""}>${markup}</a>`;
  const oc = orcaMark("opencode2");
  const codex = orcaMark("codex");
  if (view === "current") {
    const chats = [
      ["status", "Qwen4 Think · Анализ", oc, "19 ч"],
      ["session", "Qwen4 Think · Ревью", oc, "19 ч"],
      ["worker", "Qwen4 Think · Сводка", oc, "19 ч"],
      ["coordinator", "Codex · Основной чат", codex, "11 ч"],
    ];
    const shortcuts = chats.map(([key, text, mark]) => {
      const label = text + " — " + orcaTopics[key].title;
      return `<a class="orca-shortcut" href="#orca/${key}" title="${label}" aria-label="${label}"
        ${key === selected ? 'data-selected aria-describedby="orca-description"' : ""}>
        ${key === "status" ? `<span class="orca-badged">${mark}</span>` : mark}</a>`;
    });
    return `<div class="orca-window">
      ${part("workspace", "Название пространства", "<strong>Основной проект</strong><small>11 ч</small>")}
      <div class="orca-strip">
        <span class="orca-logos">${shortcuts.join("")}</span>
        ${part(
          "current",
          "Значки чатов в рабочей папке main",
          `${icon("down", 16)}<span class="orca-ref">main</span>`,
          "orca-overview",
        )}
      </div>
      <div class="orca-chats">${chats
        .map(([key, text, mark, age]) => {
          const failed = key === "status";
          const state = failed ? '<i class="orca-red"></i>' : icon("check", 17);
          return part(
            key,
            text + (failed ? ", ошибка" : ", ход завершён"),
            `${state}${mark}<span>${text}</span><small>${age}</small>`,
            "orca-chat",
          );
        })
        .join("")}</div>
    </div>`;
  }
  if (view === "child") {
    return `<div class="orca-window orca-tree">
      ${part(
        "child",
        "Родитель main, два дочерних дерева",
        `<strong>main</strong><span class="orca-count">${icon("split", 17)} 2 ${icon("down", 14)}</span>
         <span class="orca-ref">${codex} Codex · Координатор</span>`,
      )}
      <div class="orca-children">
        ${part(
          "branch",
          "Дочерняя папка Интерфейс, ветка ui",
          `<strong>Интерфейс</strong><span class="orca-ref">${oc} feature/ui</span>`,
        )}
        ${part(
          "cleanup",
          "Дочерняя папка Тесты, ветка tests",
          `<strong>Тесты</strong><span class="orca-ref">${codex} feature/tests</span>`,
        )}
      </div>
    </div>`;
  }
  return `<div class="orca-exchange">
    ${part(
      "ask",
      "Координатор отправляет запрос",
      `${tile("layers")}<strong>Координатор</strong><span>Чат Orca</span>`,
    )}
    ${orcaArrows("Текст", "Ответ")}
    ${part(
      "reply",
      "Qwen4 Think возвращает ответ",
      `${tile("cpu", "aqua")}<strong>Qwen4 Think</strong><span>OpenCode CLI</span>`,
    )}
  </div>`;
}

function orcaLegend() {
  const entries = [
    ['<i class="orca-red"></i>', "Ошибка"],
    [
      '<svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true"><path d="M2 12h4l3-9 5 18 3-9h5" fill="none" stroke="#ffc800" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
      "В работе",
    ],
    ["<b>?</b>", "Нужен ответ"],
    [icon("check", 18), "Ход завершён"],
  ];
  return `<ul class="orca-legend" aria-label="Статусы чата">${entries
    .map(([glyph, name]) => `<li><span aria-hidden="true">${glyph}</span>${name}</li>`)
    .join("")}</ul>`;
}

function orcaPage(id) {
  const { view, title, icon: symbol, text, note, heading, link: more } = orcaTopics[id];
  const parts = Object.keys(orcaTopics).filter((k) => orcaTopics[k].view === view);
  const index = parts.indexOf(id);
  const pager = [-1, 1]
    .map(
      (step) =>
        `<a class="icon-button" href="#orca/${parts[(index + step + parts.length) % parts.length]}" aria-label="${step < 0 ? "Предыдущее" : "Следующее"} пояснение">${icon(step < 0 ? "left" : "right", 18)}</a>`,
    )
    .join("");
  return `${intro()}
    <div class="orca-tabs" role="navigation" aria-label="Схемы Orca">
      ${Object.entries(orcaViews)
        .map(
          ([key, [name, image]]) =>
            `<a href="#orca/${key}" ${key === view ? 'aria-current="location"' : ""}>${icon(image, 18)}${name}</a>`,
        )
        .join("")}
    </div>
    <section class="orca-board" aria-label="${orcaViews[view][0]}">
      <div class="canvas orca-stage">
        <div class="orca-picker" role="group" aria-label="Выбери часть схемы">
          ${orcaPreview(view, id)}
        </div>
        <span class="orca-caption">${icon("pointer", 16)}${view === "ask" ? "Выбери участника обмена" : view === "current" ? "Нажми на значок или строку" : "Выбери строку на схеме"}</span>
      </div>
      <article class="orca-detail" aria-label="Пояснение">
        <div class="inspector-top">${tile(symbol)}
          <div class="pager orca-pager"><span>${index + 1} из ${parts.length}</span>${pager}</div>
        </div>
        <h2>${title}</h2>
        <p id="orca-description">${escapeHTML(text)}</p>
        ${id === "worker" || id === "coordinator" ? orcaRoles() : ""}
        <h3>${heading}</h3>
        <p>${escapeHTML(note)}</p>
        ${link(...more)}
      </article>
      ${view === "current" ? orcaLegend() : ""}
    </section>
    <section class="orca-rules">
      <h2>Как работает наш скилл</h2>
      <p>Воркер может работать в общей папке или в отдельном дереве. ${link("Как узнать воркера в списке чатов", "orca/worker")}</p>
      <dl>
        <div><dt>${icon("chat")}Для ревью</dt><dd>Воркер читает файлы в общей папке и отправляет отчёт. У каждого участника своя история чата.</dd><dd>${link("Задание воркеру", "commands/dispatch")}</dd></div>
        <div><dt>${icon("branch")}Для правок</dt><dd>Обычно воркер получает отдельную копию. Координатор переносит изменения, проверяет их и убирает свободное дерево.</dd><dd>${link("Приёмка и очистка", "resources/worktrees")}</dd></div>
        <div><dt>${icon("cpu")}Для анализа текста</dt><dd>Локальная Qwen отвечает напрямую. Для этого не нужны инструменты, дополнительный чат или воркер Orca.</dd><dd>${link("Изолированный запрос", "commands/ask")}</dd></div>
      </dl>
      <p>Внутри Codex можно поручить чтение субагенту. Такого запуска не будет в списке воркеров Orca. ${link("Чем отличается субагент Codex", "team/native")}</p>
    </section>`;
}
