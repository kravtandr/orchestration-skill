(function () {
  'use strict';

  var STORAGE_KEY = 'incident-triage-state-v1';

  var draftEl = document.getElementById('draft');
  var applyBtn = document.getElementById('apply');
  var noticeEl = document.getElementById('notice');
  var searchEl = document.getElementById('search');
  var levelEl = document.getElementById('level');
  var openEl = document.getElementById('open');
  var listEl = document.getElementById('list');
  var summaryEl = document.getElementById('summary');
  var summaryVisibleEl = document.getElementById('summary-visible');
  var summaryTotalEl = document.getElementById('summary-total');
  var summaryUnackEl = document.getElementById('summary-unack');
  var undoBtn = document.getElementById('undo');
  var emptyStateEl = document.getElementById('empty-state');

  var state = {
    rows: [],
    acked: [],
    filters: { term: '', level: 0, open: false },
    undoStack: [],
  };

  var storageAvailable = true;

  function cloneRows(rows) {
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      out.push({
        id: row.id,
        rev: row.rev,
        ts: row.ts,
        level: row.level,
        title: row.title,
      });
    }
    return out;
  }

  function isAcked(id) {
    for (var i = 0; i < state.acked.length; i++) {
      if (state.acked[i] === id) {
        return true;
      }
    }
    return false;
  }

  function setAcked(id, acknowledged) {
    var found = false;
    for (var i = 0; i < state.acked.length; i++) {
      if (state.acked[i] === id) {
        found = true;
        if (!acknowledged) {
          state.acked.splice(i, 1);
        }
        break;
      }
    }
    if (acknowledged && !found) {
      state.acked.push(id);
    }
  }

  function getFilters() {
    return {
      term: searchEl.value,
      level: Number(levelEl.value),
      open: openEl.checked,
    };
  }

  function setNotice(text, kind) {
    noticeEl.textContent = text;
    noticeEl.className = 'notice';
    if (kind) {
      noticeEl.classList.add('notice--' + kind);
    }
  }

  function saveState() {
    if (!storageAvailable) {
      return;
    }
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          rows: state.rows,
          acked: state.acked,
          filters: state.filters,
        })
      );
    } catch (_err) {
      storageAvailable = false;
    }
  }

  function loadState() {
    if (!storageAvailable) {
      return;
    }
    try {
      var raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) {
        return;
      }
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') {
        return;
      }
      if (Array.isArray(parsed.rows)) {
        var rows = [];
        for (var i = 0; i < parsed.rows.length; i++) {
          var row = parsed.rows[i];
          if (
            row &&
            typeof row.id === 'string' &&
            typeof row.rev === 'number' &&
            typeof row.ts === 'number' &&
            typeof row.level === 'number' &&
            typeof row.title === 'string'
          ) {
            rows.push({
              id: row.id,
              rev: row.rev,
              ts: row.ts,
              level: row.level,
              title: row.title,
            });
          }
        }
        state.rows = rows;
      }
      if (Array.isArray(parsed.acked)) {
        var acked = [];
        for (var j = 0; j < parsed.acked.length; j++) {
          if (typeof parsed.acked[j] === 'string') {
            acked.push(parsed.acked[j]);
          }
        }
        state.acked = acked;
      }
      if (parsed.filters && typeof parsed.filters === 'object') {
        state.filters = {
          term: typeof parsed.filters.term === 'string' ? parsed.filters.term : '',
          level:
            typeof parsed.filters.level === 'number' ? parsed.filters.level : 0,
          open: parsed.filters.open === true,
        };
      }
    } catch (_err) {
      state.rows = [];
      state.acked = [];
      state.filters = { term: '', level: 0, open: false };
      try {
        localStorage.removeItem(STORAGE_KEY);
      } catch (_ignore) {
        storageAvailable = false;
      }
    }
  }

  function applyFiltersToControls() {
    searchEl.value = state.filters.term;
    levelEl.value = String(state.filters.level);
    openEl.checked = state.filters.open;
  }

  function render() {
    state.filters = getFilters();
    var visible = Incidents.select(state.rows, state.filters, state.acked);
    var total = state.rows.length;
    var unack = 0;
    for (var i = 0; i < state.rows.length; i++) {
      if (!isAcked(state.rows[i].id)) {
        unack += 1;
      }
    }

    summaryEl.textContent = String(visible.length) + '/' + String(total) + '/' + String(unack);
    summaryVisibleEl.textContent = String(visible.length);
    summaryTotalEl.textContent = String(total);
    summaryUnackEl.textContent = String(unack);

    listEl.textContent = '';
    if (visible.length === 0) {
      emptyStateEl.hidden = total > 0 ? false : state.filters.term !== '' || state.filters.level !== 0 || state.filters.open;
      if (total === 0) {
        emptyStateEl.textContent = 'Нет загруженных инцидентов. Вставьте снимок выше.';
        emptyStateEl.hidden = false;
      } else if (visible.length === 0) {
        emptyStateEl.textContent = 'Нет инцидентов, подходящих под фильтры.';
        emptyStateEl.hidden = false;
      }
    } else {
      emptyStateEl.hidden = true;
    }

    for (var j = 0; j < visible.length; j++) {
      var row = visible[j];
      var li = document.createElement('li');
      li.className = 'incident-item';
      li.setAttribute('data-id', row.id);

      var meta = document.createElement('div');
      meta.className = 'incident-meta';

      var idSpan = document.createElement('span');
      idSpan.className = 'incident-id';
      idSpan.textContent = row.id;

      var levelSpan = document.createElement('span');
      levelSpan.className = 'incident-level';
      levelSpan.textContent = String(row.level);

      meta.appendChild(idSpan);
      meta.appendChild(levelSpan);

      var title = document.createElement('p');
      title.className = 'incident-title';
      title.textContent = row.title;

      var actions = document.createElement('div');
      actions.className = 'incident-actions';

      var acked = isAcked(row.id);
      var ackBtn = document.createElement('button');
      ackBtn.type = 'button';
      ackBtn.setAttribute('data-action', 'ack');
      ackBtn.setAttribute('aria-pressed', acked ? 'true' : 'false');
      ackBtn.textContent = acked ? 'Подтверждено' : 'Подтвердить';

      actions.appendChild(ackBtn);

      li.appendChild(meta);
      li.appendChild(actions);
      li.appendChild(title);
      listEl.appendChild(li);
    }

    undoBtn.disabled = state.undoStack.length === 0;
    saveState();
  }

  function handleApply() {
    var text = draftEl.value;
    var result = Incidents.parse(text);

    if (result.rows.length === 0 && result.invalid > 0) {
      setNotice(
        'Снимок отклонён: нет валидных инцидентов, пропущено строк: ' +
          String(result.invalid) +
          '.',
        'reject'
      );
      return;
    }

    var nextRows = cloneRows(result.rows);
    var prevById = Object.create(null);
    for (var p = 0; p < state.rows.length; p++) {
      prevById[state.rows[p].id] = state.rows[p].rev;
    }
    var nextAcked = [];
    for (var i = 0; i < state.acked.length; i++) {
      var ackId = state.acked[i];
      if (!Object.prototype.hasOwnProperty.call(prevById, ackId)) {
        continue;
      }
      for (var j = 0; j < nextRows.length; j++) {
        if (nextRows[j].id === ackId && nextRows[j].rev === prevById[ackId]) {
          nextAcked.push(ackId);
          break;
        }
      }
    }

    state.rows = nextRows;
    state.acked = nextAcked;
    state.undoStack = [];

    if (nextRows.length === 0 && result.invalid === 0) {
      setNotice('Список очищен. Некорректных строк: 0.', 'info');
    } else {
      setNotice('Некорректных строк: ' + String(result.invalid) + '.', 'info');
    }

    render();
  }

  function handleListClick(event) {
    var target = event.target;
    if (!(target instanceof Element)) {
      return;
    }
    var button = target.closest('button[data-action="ack"]');
    if (!button) {
      return;
    }
    var item = button.closest('[data-id]');
    if (!item) {
      return;
    }
    var id = item.getAttribute('data-id');
    if (!id) {
      return;
    }

    var wasAcked = isAcked(id);
    state.undoStack.push({ id: id, wasAcked: wasAcked });
    setAcked(id, !wasAcked);
    render();
  }

  function handleUndo() {
    if (state.undoStack.length === 0) {
      return;
    }
    var entry = state.undoStack.pop();
    setAcked(entry.id, entry.wasAcked);
    render();
  }

  applyBtn.addEventListener('click', handleApply);
  searchEl.addEventListener('input', render);
  levelEl.addEventListener('change', render);
  openEl.addEventListener('change', render);
  listEl.addEventListener('click', handleListClick);
  undoBtn.addEventListener('click', handleUndo);

  try {
    localStorage.setItem(STORAGE_KEY + '-probe', '1');
    localStorage.removeItem(STORAGE_KEY + '-probe');
  } catch (_err) {
    storageAvailable = false;
  }

  loadState();
  state.undoStack = [];
  applyFiltersToControls();
  render();
})();