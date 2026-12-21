/*
 * app.js — интерфейс диспетчера инцидентов.
 *
 * Использует обе публичные функции model.js (Incidents.parse и Incidents.select),
 * не дублируя код модели. Все данные трактуются как недоверенный текст и
 * вставляются только через textContent. Без inline-обработчиков, без сети.
 */
'use strict';

(function () {
  var STORAGE_KEY = 'incident-triage-v1';

  // Состояние приложения.
  var rows = [];            // живые строки {id, rev, ts, level, title}
  var acks = new Map();     // id -> rev (подтверждение привязано к ревизии)
  var undoStack = [];       // LIFO: {id, prevAcked, rev}
  var storageOk = true;     // ложь, если localStorage недоступен/отклонён

  // Ссылки на DOM.
  var draftEl, applyBtn, noticeEl, searchEl, levelEl, openEl,
      listEl, summaryEl, undoBtn, emptyEl;

  // -------------------------------------------------------------------------
  // Вспомогательные функции
  // -------------------------------------------------------------------------

  function currentFilters() {
    return {
      term: searchEl.value,
      level: Number(levelEl.value),
      open: openEl.checked
    };
  }

  function ackedIds() {
    return Array.from(acks.keys());
  }

  function isValidRow(row) {
    return row != null && typeof row === 'object'
      && typeof row.id === 'string'
      && typeof row.rev === 'number' && Number.isInteger(row.rev)
      && typeof row.ts === 'number' && Number.isInteger(row.ts)
      && typeof row.level === 'number' && Number.isInteger(row.level)
      && row.level >= 1 && row.level <= 3
      && typeof row.title === 'string';
  }

  // Оставляет подтверждения только там, где id И rev остались без изменений.
  function rebuildAcks(oldAcks, newRows) {
    var revById = new Map();
    for (var i = 0; i < newRows.length; i++) {
      revById.set(newRows[i].id, newRows[i].rev);
    }
    var next = new Map();
    oldAcks.forEach(function (rev, id) {
      if (revById.has(id) && revById.get(id) === rev) {
        next.set(id, rev);
      }
    });
    return next;
  }

  function mapToObj(map) {
    var obj = {};
    map.forEach(function (rev, id) {
      obj[id] = rev;
    });
    return obj;
  }

  // -------------------------------------------------------------------------
  // Рендеринг
  // -------------------------------------------------------------------------

  function buildRow(row) {
    var li = document.createElement('li');
    li.className = 'row';
    li.setAttribute('data-id', row.id);

    var head = document.createElement('div');
    head.className = 'row-head';

    var idSpan = document.createElement('span');
    idSpan.className = 'row-id';
    idSpan.textContent = row.id; // недоверенный текст — только textContent

    var levelSpan = document.createElement('span');
    levelSpan.className = 'row-level level-' + row.level;
    levelSpan.textContent = 'Уровень ' + row.level;

    head.appendChild(idSpan);
    head.appendChild(levelSpan);

    var titleSpan = document.createElement('span');
    titleSpan.className = 'row-title';
    titleSpan.textContent = row.title; // недоверенный текст — только textContent

    var acked = acks.has(row.id);
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ack';
    btn.setAttribute('data-action', 'ack');
    btn.setAttribute('aria-pressed', acked ? 'true' : 'false');
    btn.textContent = acked ? 'Подтверждено' : 'Подтвердить';

    li.appendChild(head);
    li.appendChild(titleSpan);
    li.appendChild(btn);
    return li;
  }

  function render() {
    var visible = Incidents.select(rows, currentFilters(), ackedIds());

    var items = [];
    for (var i = 0; i < visible.length; i++) {
      items.push(buildRow(visible[i]));
    }
    listEl.replaceChildren.apply(listEl, items);

    // Сводка V/T/U: V — видимые, T — всего живых, U — неподтверждённые среди всех живых.
    var V = visible.length;
    var T = rows.length;
    var U = 0;
    for (var j = 0; j < rows.length; j++) {
      if (!acks.has(rows[j].id)) {
        U++;
      }
    }
    summaryEl.textContent = V + '/' + T + '/' + U;

    // Кнопка отмены отключена, когда стек пуст.
    undoBtn.disabled = undoStack.length === 0;

    // Пустое состояние.
    if (visible.length === 0) {
      emptyEl.hidden = false;
      emptyEl.textContent = rows.length === 0
        ? 'Инцидентов нет. Вставьте снимок событий выше и нажмите «Применить».'
        : 'Ничего не найдено по текущим фильтрам.';
    } else {
      emptyEl.hidden = true;
    }
  }

  // -------------------------------------------------------------------------
  // Действия
  // -------------------------------------------------------------------------

  function applyDraft() {
    var result = Incidents.parse(draftEl.value);

    // Отклонение: нет действующих строк и есть невалидные — сохраняем всё предыдущее.
    if (result.rows.length === 0 && result.invalid > 0) {
      noticeEl.textContent = 'Импорт отклонён: в снимке нет ни одной действующей записи, '
        + 'а некорректных строк — ' + result.invalid + '. Текущее состояние сохранено.';
      noticeEl.classList.add('reject');
      return;
    }

    // Обычный импорт.
    rows = result.rows;
    noticeEl.textContent = String(result.invalid); // десятичное целое, включая 0
    noticeEl.classList.remove('reject');
    undoStack = [];                                 // очистить стек отмены
    acks = rebuildAcks(acks, rows);                 // оставить только выжившие id+rev
    render();
    saveState();
  }

  function toggleAck(id) {
    var row = null;
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].id === id) {
        row = rows[i];
        break;
      }
    }
    if (row == null) {
      return; // id уже не жив — подтверждать нечего
    }

    var wasAcked = acks.has(id);
    if (wasAcked) {
      acks.delete(id);
    } else {
      acks.set(id, row.rev);
    }
    undoStack.push({ id: id, prevAcked: wasAcked, rev: row.rev });
    render();
    saveState();
  }

  function undo() {
    if (undoStack.length === 0) {
      return;
    }
    var entry = undoStack.pop();
    if (entry.prevAcked) {
      acks.set(entry.id, entry.rev); // вернуть подтверждение
    } else {
      acks.delete(entry.id);          // снять подтверждение
    }
    render(); // отмена не меняет фильтры
    saveState();
  }

  function onListClick(event) {
    var target = event.target;
    if (target == null || typeof target.closest !== 'function') {
      return;
    }
    var btn = target.closest('[data-action="ack"]');
    if (btn == null) {
      return;
    }
    var li = btn.closest('[data-id]');
    if (li == null) {
      return;
    }
    toggleAck(li.getAttribute('data-id'));
  }

  function onFilterChange() {
    render();
    saveState();
  }

  // -------------------------------------------------------------------------
  // Сохранение / восстановление (localStorage)
  // -------------------------------------------------------------------------

  function saveState() {
    if (!storageOk) {
      return;
    }
    try {
      var data = {
        rows: rows,
        acks: mapToObj(acks),
        filters: currentFilters()
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch (err) {
      storageOk = false; // хранилище отклонено/переполнено — работаем в памяти
    }
  }

  function loadState() {
    var raw;
    try {
      raw = localStorage.getItem(STORAGE_KEY);
    } catch (err) {
      storageOk = false; // хранилище недоступно — стартуем со значениями по умолчанию
      return;
    }
    if (raw == null) {
      return; // ничего не сохранено — доска пуста
    }

    var data;
    try {
      data = JSON.parse(raw);
    } catch (err) {
      return; // повреждённое хранилище — стартуем безопасно (пусто)
    }
    if (data == null || typeof data !== 'object') {
      return;
    }

    if (Array.isArray(data.rows)) {
      var clean = [];
      for (var i = 0; i < data.rows.length; i++) {
        if (isValidRow(data.rows[i])) {
          clean.push(data.rows[i]);
        }
      }
      rows = clean;
    }

    if (data.acks != null && typeof data.acks === 'object' && !Array.isArray(data.acks)) {
      var next = new Map();
      var entries = Object.keys(data.acks);
      for (var k = 0; k < entries.length; k++) {
        var id = entries[k];
        var rev = data.acks[id];
        if (typeof rev === 'number' && Number.isInteger(rev)) {
          next.set(id, rev);
        }
      }
      acks = next;
    }

    if (data.filters != null && typeof data.filters === 'object') {
      if (typeof data.filters.term === 'string') {
        searchEl.value = data.filters.term;
      }
      var lv = Number(data.filters.level);
      if (Number.isInteger(lv) && lv >= 0 && lv <= 3) {
        levelEl.value = String(lv);
      }
      openEl.checked = data.filters.open === true;
    }
  }

  // -------------------------------------------------------------------------
  // Инициализация
  // -------------------------------------------------------------------------

  function init() {
    draftEl = document.getElementById('draft');
    applyBtn = document.getElementById('apply');
    noticeEl = document.getElementById('notice');
    searchEl = document.getElementById('search');
    levelEl = document.getElementById('level');
    openEl = document.getElementById('open');
    listEl = document.getElementById('list');
    summaryEl = document.getElementById('summary');
    undoBtn = document.getElementById('undo');
    emptyEl = document.getElementById('empty');

    loadState();

    applyBtn.addEventListener('click', applyDraft);
    undoBtn.addEventListener('click', undo);
    listEl.addEventListener('click', onListClick);
    searchEl.addEventListener('input', onFilterChange);
    levelEl.addEventListener('change', onFilterChange);
    openEl.addEventListener('change', onFilterChange);

    render();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();