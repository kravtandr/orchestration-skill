"use strict";

// Keep the independent CLI experiment separate from the original model profiles.
const studySections = {
  development: ["Разработка", "Очередь SQLite, квоты, навигация, логи, приложение с нуля"],
  outcomes: ["Парные замеры", "Восемь пар, скорость и качество, один Codex, автовыбор, Python 3.9, JavaScript, SQL, SQLite, тесты, первая версия, контрольные запуски"],
  testing: [
    "Качество тестов",
    "Мутации, ошибки, покрытие, фокус, клавиатура, контраст, доступность приложений",
  ],
  context: ["Длинный вход", "Контекст, токены, скорость потока, поиск, длинные логи, ask, 849 КБ"],
  code: ["Чтение кода", "Ревью, порядок файлов, точность, ошибки, контроль инструментов"],
  teams: ["Стратегии", "Параллельная работа, пара, черновик, доработка, скорость команды"],
  parallelism: ["Один и команда", "Ускорение разработки, четыре модели, время до приёмки, таймлайн, CLI, параллелизм, по очереди, прогноз и факт, точность Markdown, лимит вывода Qwen"],
  method: ["Методика", "Калибровка, проверка моделей, критерии, повторные прогоны, ограничения"],
};
const studyAgents = {
  codex: ["Astra", "GPT-6.3 · medium", "terminal"],
  kimi: ["Kimi", "K3.1 Pro Highspeed", "layers"],
  cursor: ["Cursor", "Composer 2.5 *", "pointer"],
  opencode2: ["Qwen", "Qwen4 Think", "cpu"],
};
const studyTasks = {
  queue: [
    "Очередь SQLite",
    "Проект с нуля",
    "Четыре очереди прошли основные проверки. После первого прогона проверили сохранность произвольного JSON. Только Astra сохранила точность дроби и число 1e400. Это единственная причина разницы в приёмке Astra и Kimi. У Cursor также одна из 24 серий одновременного запуска восьми процессов завершилась блокировкой.",
  ],
  quota: [
    "Лимиты подписок",
    "Python · исправление",
    "Фиксированный снимок скилла проходил 3 из 14 групп. Astra, Kimi и Qwen исправили все случаи. В варианте Cursor остались две ошибки с границей свежести и нерелевантным пулом. Выбранное решение Astra подключено к оркестратору.",
  ],
  browser: [
    "Навигация",
    "JavaScript · исправление",
    "До исправления сайт проходил 3 из 16 групп. При трёх быстрых кликах Qwen и Cursor оставляли открытой первую карточку вместо последней. Это повторилось в Chromium и WebKit. В справочнике используется исправление Astra.",
  ],
  corpus: [
    "Аудит логов",
    "48 файлов · 3,95 МБ",
    "Все четыре скрипта верно обработали 144 тысячи строк и прошли отдельный тест на 1,62 млн строк при ограничении памяти процесса 64 МиБ. Размер файлов описывает доступные данные. Модель могла написать программу, прочитав только небольшую часть.",
  ],
  inbox: [
    "Разбор инцидентов",
    "Веб-приложение с нуля",
    "Четыре самостоятельные сборки по пять файлов. Семь групп проверили логику в Node.js, десять — поведение в Chromium. Ещё десять проверок в WebKit подтвердили результат. Среди сценариев — отмена со скрытой строкой, перезагрузка, недоступное хранилище и ширина 360 пикселей.",
  ],
};
const inputTasks = {
  small: [
    "5,3 КБ",
    "24 сервиса",
    "У Qwen сначала верны три строки. Спустя 19,1 секунды модель сама прислала исправление до 8/8. В зачёте остаётся первый ответ. Один этот результат не доказывает, что увеличение входа повышает точность.",
  ],
  long: [
    "82 КБ",
    "500 сервисов",
    "У Cursor все идентификаторы верны, два числовых остатка вычислены неверно. При повторяемых расчётах лучше дать модели написать проверяемый скрипт.",
  ],
  deep: [
    "195 КБ · A",
    "1 200 сервисов",
    "Первый набор данных. Все четыре маршрута верно выбрали версии, связали три таблицы и вычислили восемь остатков. Во второй серии изменены ключи, порядок и значения.",
  ],
  cross: [
    "195 КБ · Б",
    "1 200 сервисов",
    "В первом ответе Cursor было 7/8 и посторонний вызов поиска. Это наблюдение исключено из сравнения. В таблице показана единственная повторная попытка без посторонних инструментов. В ней ошибочны один идентификатор и один остаток.",
  ],
  wide: [
    "849 КБ · A",
    "5 200 сервисов",
    "Через Orca эту версию выполняла Kimi. Отдельная изолированная попытка Qwen через ask закончилась без подтверждения модели или завершения ответа. Её нельзя оценивать как ноль верных строк.",
  ],
  far: [
    "849 КБ · Б",
    "5 200 сервисов",
    "Одинаковая таблица заняла разное число токенов у Kimi и Qwen. В первой генерации Qwen достигнут предел ответа, OpenCode продолжил работу. Модель верно завершила все восемь строк. Полное окно в миллион токенов не проверялось.",
  ],
};
const reviewTasks = {
  code: [
    "По имени",
    "Прямой порядок",
    "У Cursor ответ удалось извлечь из последней реплики. В сообщении о сдаче его не оказалось. В обоих порядках Kimi приняла возраст 900,75 секунды за просрочку. Замороженный код сначала округлял возраст вниз до 900.",
  ],
  inverse: [
    "В обратном порядке",
    "Те же вопросы",
    "У Qwen одна ошибка в пересечении путей. Первые 12/12 у Cursor исключены из-за вызова Python, JSON был в поле reportPath. Чистый повтор дал 11/12. Ответ снова пришлось извлечь из последней реплики. Cursor ожидал две строки SQLite, фактически сохранялась одна.",
  ],
};
const sNum = (n) => n.toLocaleString("ru-RU", { maximumFractionDigits: 1 });
const sTime = (n) => sNum(n) + " с";
const ratio = (r) => r.passed + "/" + r.total;
const warning = (r) => r.accepted === false || r.passed < r.total;
const researchRows = () => Object.keys(studyAgents).map((id) => routes.find((r) => r.key === id));
const studyDate = (date = skill.study.meta.date) =>
  new Date(date).toLocaleDateString("ru-RU", {
    timeZone: "UTC",
    dateStyle: "long",
  });

function validReading(field, group, key) {
  const first = field[group][key];
  if (!first?.excluded) return first;
  const replacement = field[group][key === "cross" ? "recross" : "recode"];
  return replacement?.excluded ? undefined : replacement;
}

function studyCard(card) {
  const f = card.field;
  if (!f) return "";
  const { inbox } = f.development;
  return `<span class="field-line"><span>Приложение с нуля</span>
    <b>${ratio(inbox)} · ${sTime(inbox.s)}</b></span>`;
}

function studyDetail(card) {
  const f = card.field;
  if (!f) return "";
  const code = ["code", "inverse"].map((k) => validReading(f, "code", k));
  const largest = Object.values(f.context)
    .filter((x) => !x.excluded && x.first_input)
    .sort((a, b) => b.first_input - a.first_input)[0];
  return `<h3>Разработка в Orca</h3>
    <div class="field-list">${Object.entries(f.development)
      .map(
        ([key, r]) =>
          `<div><span>${studyTasks[key][0]}</span><b class="${warning(r) ? "caution" : ""}">${ratio(r)}${!r.accepted ? " †" : ""}</b><b>${sTime(r.s)}</b></div>`,
      )
      .join("")}</div>
    ${Object.values(f.development).some((x) => !x.accepted) ? "<p>† Решение не принято с учётом дополнительных проверок.</p>" : ""}
    <h3>Тесты приложения</h3>
    <p>Обнаружено ${f.test_quality.detected} из ${f.test_quality.total} внесённых ошибок. ${f.test_quality.keyboard ? "После подтверждения можно продолжить с клавиатуры." : "После подтверждения строки теряется фокус."}</p>
    ${link("Проверка тестов", "study/testing")}
    <h3>Чтение 25 файлов</h3>
    <p>${code.map((r, i) => `${i ? "Обратный" : "Прямой"} порядок — ${r ? ratio(r) + " за " + sTime(r.s) : "нет оценки"}.`).join(" ")}
    ${f.code.inverse.excluded ? "Для обратного порядка взят чистый повтор. Оба ответа извлечены из журнала." : ""}</p>
    ${
      largest
        ? `<h3>Самый большой измеренный вход</h3>
      <p>${sNum(largest.first_input)} токенов в первом запросе. Верно ${ratio(largest)} за ${sTime(largest.s)}.</p>`
        : ""
    }
    ${f.stream ? `<p>Медиана потока — ${sNum(f.stream.median_tps)} ток/с с учётом рассуждений. Выборка из ${f.stream.n} сверок таблиц через Orca.</p>` : ""}
    ${link("Все измерения и ограничения", "study")}`;
}

function studyNote(title, text, next = "") {
  return `<article class="study-note"><h3>${title}</h3><p>${text}</p>${next}</article>`;
}

function developmentTotals(rows) {
  const cells = rows.map(({ key, card }) => {
    const tasks = Object.values(card.field.development);
    const full = tasks.filter((r) => r.passed === r.total).length;
    const accepted = tasks.filter((r) => r.accepted).length;
    return `<td><span class="mobile-model">${studyAgents[key][0]}</span>
      <span><b>${accepted} из ${tasks.length}</b><small>Основные тесты · ${full}/${tasks.length}</small></span></td>`;
  });
  return `<tfoot><tr><th scope="row">Принято задач<small>С учётом доп. проверок</small></th>${cells.join("")}</tr></tfoot>`;
}

function studyPage(tab) {
  const tabs = Object.entries(studySections)
    .map(([k, [label]]) => `<a href="#study/${k}" ${k === tab ? 'aria-current="true"' : ""}>${label}</a>`)
    .join("");
  let body;
  if (tab === "method") body = studyMethod();
  else if (tab === "testing") body = studyQuality();
  else if (tab === "teams") body = teamStudy();
  else if (tab === "parallelism") body = parallelStudy();
  else if (tab === "outcomes") body = pairedStudy();
  else body = studyMatrix(tab);
  const date = tab === "outcomes" ? skill.paired.date : tab === "parallelism" ? skill.parallelism.date : skill.study.meta.date;
  return `${intro(`<div class="study-date">${icon("chart", 19)}${studyDate(date)}</div>`)}
    <div class="study-tabs" role="group" aria-label="Разделы исследования">${tabs}</div>
    <section class="study">${body}</section>`;
}

function studyMatrix(tab) {
  const rows = researchRows();
  const dev = tab === "development";
  const [title, tasks, comparison] = {
    development: ["Пять задач разработки", studyTasks, "Время проверки"],
    context: ["Сверка трёх таблиц", inputTasks, "Токены на входе"],
    code: ["Вопросы по коду скилла", reviewTasks, "Токены на входе"],
  }[tab];
  const hint = {
    development:
      "В каждой ячейке показан первый запуск и число пройденных проверок. Знак † отмечает отклонённые решения.",
    context: "Оценка за восемь полных строк по четыре поля. Для Cursor на 195 КБ · Б взят чистый повтор.",
    code: "Два порядка одних и тех же 25 файлов, 217 875 байт. В каждом вопросе нужно верно назвать все три значения.",
  }[tab];
  const research = rows.map((r) => r.card.field);
  const records = Object.entries(tasks).map(([id, labels]) => ({
    id,
    labels,
    values: research.map((f) => validReading(f, tab, id)),
  }));
  const alt = dev ? "check_s" : "first_input";
  const bar = (value, limit, isTime) =>
    value == null
      ? '<span class="study-empty">Нет данных</span>'
      : `<b>${isTime ? sTime(value) : sNum(value)}</b><span class="track" aria-hidden="true"><i style="width:${((100 * value) / limit).toFixed(2)}%"></i></span>`;
  const table = records
    .map(({ id, labels: [label, sub, notes], values }) => {
      const max = (key) => Math.max(1, ...values.map((r) => r?.[key] || 0));
      const cells = values
        .map((r, i) => {
          const tag = `<span class="mobile-model">${studyAgents[rows[i].key][0]}</span>`;
          if (!r) return `<td>${tag}<span class="study-empty">Нет прогона</span></td>`;
          return `<td>${tag}<div class="study-cell">
        <span class="observed">${bar(r.s, max("s"), true)}</span>
        <span class="secondary">${bar(r[alt], max(alt), dev)}</span>
        <span class="score ${warning(r) ? "caution" : ""}">${ratio(r)}${r.accepted === false ? " †" : ""}</span>
      </div></td>`;
        })
        .join("");
      return `<tr><th scope="row"><button class="study-topic" aria-expanded="false" aria-controls="note-${id}">
        ${icon("down", 16)}<span>${label}<small>${sub}</small></span></button></th>${cells}</tr>
      <tr id="note-${id}" class="study-explain" hidden><td colspan="5">${notes}</td></tr>`;
    })
    .join("");
  const headers = rows
    .map((r) => {
      const [name, detail, symbol] = studyAgents[r.key];
      return `<th scope="col"><a href="#models/${r.key}">${icon(symbol, 17)}<span>${name}<small>${detail}</small></span></a></th>`;
    })
    .join("");
  return `<div class="study-panel">
    <div class="study-head"><h2>${title}</h2>
      <div class="switch" role="group" aria-label="Показатель сравнения">
        <button data-metric="observed" aria-pressed="true">Время ответа</button>
        <button data-metric="secondary" aria-pressed="false">${comparison}</button>
      </div></div>
    <p class="study-hint">${hint}</p>
    <table class="study-matrix" data-metric-view="observed" aria-label="${title}">
      <thead><tr><th scope="col">${dev ? "Задача" : "Входные данные"}</th>${headers}</tr></thead>
      <tbody>${table}</tbody>
      ${dev ? developmentTotals(rows) : ""}
    </table>
    <div class="study-tail"><span>${icon("down", 16)} Раскройте строку для разбора. Шкала своя в каждой строке.</span>
     <span>* У Cursor подтверждена только настройка запуска.</span></div></div>
    ${studyNotes(tab, rows)}`;
}

function studyNotes(tab, rows) {
  const fields = Object.fromEntries(rows.map((r) => [r.key, r.card.field]));
  const q = fields.opencode2;
  let cards = [];
  if (tab === "development") {
    cards = [
      studyNote(
        "Когда важен срок",
        "Astra medium быстрее остальных на всех пяти задачах. Kimi прошла те же основные проверки. Результаты разошлись на точности чисел в очереди. На каждую задачу пришёлся один исходный запуск для каждого профиля.",
        link("Как выбирать исполнителя", "resources/choice"),
      ),
      studyNote(
        "Как разделить расход",
        "Kimi можно поручить отдельную часть с чётким интерфейсом. Cursor справился с приложением и обработкой файлов. Локальная Qwen полезна для фоновых задач с тестами. Проверяйте лимиты перед каждой серией.",
        link("Сравнение стратегий", "study/teams"),
      ),
    ];
  } else if (tab === "context") {
    const far = q.context.far,
      k = fields.kimi.context.far;
    const ask = q.isolated;
    cards = [
      studyNote(
        "Длинный вход в Orca",
        `На одних данных Kimi справилась за ${sTime(k.s)}, Qwen за ${sTime(far.s)}. Первый запрос занял ${sNum(k.first_input)} и ${sNum(far.first_input)} токенов соответственно. Счётчики включают инструкции. Оба окна настроены на 1 048 576 токенов.`,
        link("Что учитывают при выборе", "resources/choice"),
      ),
      studyNote(
        "Скорость локальной Qwen",
        `Медиана потока составила ${sNum(q.stream.median_tps)} ток/с с учётом рассуждений в ${q.stream.n} сверках. На самом большом входе до первого токена прошло ${sTime(far.first_token_s)}. В этот интервал входят обработка запроса и возможная очередь.`,
        link("Карточка Qwen", "models/opencode2"),
      ),
      studyNote(
        "Отдельно через ask",
        `В изолированном режиме на 82 КБ — ${ratio(ask.long)} за ${sTime(ask.long.s)}, на 195 КБ — ${ratio(ask.deep)} за ${sTime(ask.deep.s)}. На 849 КБ спустя ${sTime(ask.wide.s)} нет подтверждённого ответа. Причина не установлена.`,
      ),
      studyNote(
        "Когда лучше написать скрипт",
        "Для точных расчётов по логам все четыре модели подготовили рабочие скрипты на 48 файлов. Такой результат можно заново проверить на изменённых записях. Объём файлов и размер запроса к модели измеряются отдельно.",
        link("Проверки разработки", "study/development"),
      ),
    ];
  } else {
    cards = [
      studyNote(
        "Два вида ошибок",
        "Kimi дважды неверно определила, когда устаревает квота. Qwen в обратном порядке ошиблась в конфликте путей. Выполнение замороженного кода позволяет проверить каждое спорное утверждение. Два порядка не дают основания для общего вывода об эффекте позиции.",
      ),
      studyNote(
        "Особенность Cursor",
        "В обратном порядке показан контрольный повтор. В обеих зачтённых попытках пришлось извлекать ответ из журнала. На практике координатору нужно отдельно проверить наличие результата в отчёте.",
        link("Как велся подсчёт", "study/method"),
      ),
    ];
  }
  return `<div class="study-notes">${cards.join("")}</div>`;
}

function teamStudy() {
  const { solo, pair, navigation: n } = skill.study.comparisons;
  const rows = researchRows();
  const nav = (id) => rows.find((r) => r.key === id).card.field.development.browser;
  const max = Math.max(...pair.wall_s, ...solo.wall_s);
  const track = (title, value, model) => `<div class="time-row ${model}">
    <span>${title}</span><span class="time-line" aria-hidden="true"><i style="width:${(value / max) * 100}%"></i></span>
    <b>${sTime(value)}</b></div>`;
  const trials = solo.wall_s
    .map(
      (time, i) => `<div class="time-group"><h3>Попытка ${i + 1}</h3>
    ${track("Astra одна", time, "alone")}
    <div class="time-pair">${track("Интерфейс · Astra", pair.ui_s[i], "panel")}
    ${track("Ядро · Kimi", pair.core_s[i], "core")}</div>
    <p>Пара завершила за <b>${sTime(pair.wall_s[i])}</b></p></div>`,
    )
    .join("");
  return `<div class="study-panel">
    <div class="study-head"><h2>Одно приложение, два способа разработки</h2></div>
    <p class="study-hint">Все шесть сборок прошли 17 групп проверок и дополнительный прогон в WebKit. В паре участники стартовали одновременно и работали в разных деревьях Git.</p>
    <div class="time-chart">${trials}</div>
    <div class="study-outcome"><div><span>Медиана одной Astra</span><strong>${seconds(solo.median_s)}</strong></div>
      <div><span>Медиана пары</span><strong>${seconds(pair.median_s)}</strong></div>
      <p>Разница медиан — ${seconds(Math.abs(pair.median_s - solo.median_s))}. В трёх парах время определял интерфейс. Ускорение от разделения этой задачи не подтверждено.</p></div>
    </div><div class="study-notes">
      ${studyNote("Расход при разделении", `Медиана вывода Codex снизилась с ${sNum(solo.codex.output)} до ${sNum(pair.codex.output)} токенов. Вход без кэша вырос с ${sNum(solo.codex.uncached_input)} до ${sNum(pair.codex.uncached_input)}. Дополнительно у Kimi медиана составила ${sNum(pair.kimi.output)} токенов вывода. Переводить это в деньги или проценты подписки нельзя.`)}
      ${studyNote("Как выбирать границу", "При большой общей части оставьте работу одному исполнителю. Пара полезна, если обе части достаточно велики и их можно проверить раздельно. В расчёт времени включайте более медленную часть, стыковку и повторное тестирование.", link("Принципы делегирования", "strategies"))}
      ${studyNote("Черновик перед правкой", `Навигацию Astra исправила за ${sTime(nav("codex").s)}. В отдельном опыте черновик Qwen занял ${sTime(n.draft_s)}, реализация Astra ещё ${sTime(n.after_draft_s)}. Сумма — ${sTime(n.draft_s + n.after_draft_s)} без ожидания передачи. Оба варианта прошли проверку.`)}
      ${studyNote("Повтор после ошибки", `По запасу подписки выбрали Cursor. За ${sTime(nav("cursor").s)} он прошёл ${ratio(nav("cursor"))}. Отдельная доработка ещё за ${sTime(n.repair_s)} дала ${n.passed}/16, но только ${n.extra_passed}/${n.extra_total} дополнительных проверок. Регрессии в переходах исключили приёмку.`)}
    </div>`;
}

function studyMethod() {
  const { attempts, proof } = skill.study.meta;
  const topics = [
    [
      "Что сравнивали",
      `${attempts} попытки включают основные задания, отдельные этапы стратегий, повторы и один сбой. Это измерения связки модели, клиента, инструментов и текущей нагрузки. Короткий набор из восьми вопросов в число попыток не включён.`,
    ],
    [
      "Что подтверждено",
      `Журналы связанной сессии подтвердили модель в ${proof.verified} случаях. У Cursor в ${proof.launch} случаях подтверждена только настройка запуска. В одном запросе Qwen отсутствует подтверждение завершения. Доказательство модели не устанавливает способ оплаты.`,
    ],
    [
      "Как считали время",
      "От начала запуска до первого отчёта Orca, для ask до проверенного ответа. Проверка измерена отдельно. В ней есть запуск среды и основной набор. Дополнительные тесты, ручное чтение и ожидание приёмки в эти числа не входят. Длина полос сравнима только внутри строки.",
    ],
    [
      "Что проверяли",
      "Новые деревья одного Git HEAD, одинаковый контракт и независимые тесты. Два исправления относятся к коду скилла и его сайта. Очередь SQLite и приложение созданы с нуля. Данные аудита синтетические. Отдельные тесты на блокировки, точность чисел и переходы проводились после основной серии.",
    ],
    [
      "Как считали точность",
      "В таблицах нужен точный ответ во всех четырёх полях строки. В вопросе по коду — во всех трёх полях. Размер задания в байтах не включает служебную обвязку Orca. Для первого запроса учтены системный текст и кэш провайдера, если они доступны.",
    ],
    [
      "Какие прогоны исключены",
      "В двух запусках Cursor наблюдались дополнительные вызовы инструментов. Первичные результаты 7/8 и 12/12 сохранены отдельно. В сравнение попали по одному чистому повтору с тем же текстом. При отсутствии JSON в отчёте засчитывали только неизменённый ответ из связанной сессии.",
    ],
    [
      "Два отдельных сравнения",
      "Для утилиты время идёт от старта плана до проверки. В парных замерах отсчёт начинается раньше, с подготовки запуска или выбора исполнителей. Первая версия и результат после исправлений оцениваются раздельно. Эти серии не входят в основную выборку.",
    ],
    [
      "Пределы вывода",
      "По одному запуску на основной контракт. Три повтора каждой стратегии на приложении, повторные входы и близкие проверки зависимы. Нет статистического рейтинга, гарантии следующего ответа и оценки цены. Квоты проверяют заново в Orca.",
    ],
  ];
  return `<article class="study-panel study-method"><h2>Как читать результаты</h2>
    ${topics.map(([label, text]) => `<div><h3>${label}</h3><p>${text}</p></div>`).join("")}
    ${link("Уровни подтверждения модели", "resources/proof")}</article>`;
}

function studyAction(button) {
  if (button.dataset.paired) {
    showPaired(button);
  } else if (button.dataset.trial) {
    showTrial(button);
  } else if (button.matches(".study-topic")) {
    const detail = document.getElementById(button.getAttribute("aria-controls"));
    detail.hidden = !detail.hidden;
    button.setAttribute("aria-expanded", String(!detail.hidden));
  } else if (button.dataset.metric) {
    const table = main.querySelector(".study-matrix");
    table.dataset.metricView = button.dataset.metric;
    for (const other of main.querySelectorAll("[data-metric]"))
      other.setAttribute("aria-pressed", String(button === other));
  }
}

function studyQuality() {
  const { solo, pair } = skill.study.comparisons.mutations;
  const groups = { validation: "Входные данные", resolution: "Версии и сортировка", selection: "Фильтрация" };
  const columns = researchRows()
    .map(({ key, card }) => {
      const q = card.field.test_quality;
      const [name, detail] = studyAgents[key];
      return `<div class="test-row">
      <a href="#models/${key}">${name}<small>${detail}</small></a>
      ${Object.entries(groups)
        .map(
          ([label, title]) => `<div class="test-group">
        <span>${title}</span><div class="test-blocks" aria-hidden="true">${Array.from(
          { length: 8 },
          (_, i) => `<i class="${i < q.groups[label] ? "found" : ""}"></i>`,
        ).join("")}</div>
        <b>${q.groups[label]}/8</b></div>`,
        )
        .join("")}
      <strong>${q.detected}/${q.total}</strong>
    </div>`;
    })
    .join("");
  return `<div class="study-panel test-panel">
    <div class="study-head"><h2>Какие ошибки поймали тесты</h2></div>
    <p class="study-hint">Все четыре приложения прошли 17 проверок из 17. Затем в общий эталон по очереди внесли 24 ошибки и каждый раз запускали тесты всех авторов.</p>
    <div class="test-labels" aria-hidden="true"><span>Автор тестов</span>
      ${Object.values(groups)
        .map((g) => `<span>${g}</span>`)
        .join("")}<span>Всего</span></div>
    ${columns}
    <div class="study-tail"><span>Каждая закрашенная ячейка означает одну найденную ошибку.</span>
    <span>* У Cursor подтверждена только настройка запуска.</span></div>
  </div>
  <div class="study-notes">
    ${studyNote("Где остались пробелы", "Qwen пропустила восстановление записи после удаления. Kimi не заметила две ошибки в фильтрах. Тесты Cursor пропустили 13 дефектов, включая выбор устаревшей ревизии и неверный порядок строк. Это ошибки, которые внесли в эталон для проверки тестов.")}
    ${studyNote("Повторяемость", `Три самостоятельные реализации Astra дали ${solo.join(", ")} из 24. В трёх парных сборках тесты ядра от Kimi нашли ${pair.join(", ")}. Это отдельная проверка уже написанных тестов. Она не увеличивает число запусков агентов.`, link("Сравнить одиночную и парную работу", "study/teams"))}
    ${studyNote("Клавиатура и вёрстка", "На ширине 360 и 1280 пикселей у Astra и Kimi после Enter фокус остался на кнопке. Tab перевёл к следующей записи. У Qwen и Cursor фокус терялся. У Qwen сканер axe отметил слабый контраст подзаголовка. У Cursor на ширине 360 пикселей подпись вышла за край карточки на 14,5 пикселя.")}
    ${studyNote("Как применить", "Для важного инварианта создайте небольшой отрицательный контроль. Если тесты пропустят заведомую поломку, дополните их перед приёмкой. Результат зависит от выбранных мутаций и не измеряет полноту покрытия всей программы.", link("Методика исследования", "study/method"))}
  </div>`;
}
