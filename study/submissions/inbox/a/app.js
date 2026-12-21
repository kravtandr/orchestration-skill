(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const search = byId('search');
  const level = byId('level');
  const open = byId('open');
  const undo = byId('undo');
  const list = byId('list');
  const key = 'incident-desk.v1';
  const history = [];
  let rows = [];
  let acked = new Set();

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function restore() {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return;
      const state = JSON.parse(raw);
      const f = state.filters;
      if (!Array.isArray(state.rows) || !Array.isArray(state.acked) ||
          typeof f?.term !== 'string' || ![0, 1, 2, 3].includes(f.level) ||
          typeof f.open !== 'boolean') return;
      const result = Incidents.parse(state.rows.map(r => JSON.stringify(r)).join('\n'));
      const ids = new Set(result.rows.map(r => r.id));
      if (result.invalid || ids.size !== state.rows.length ||
          !state.acked.every(id => ids.has(id))) return;
      rows = result.rows;
      acked = new Set(state.acked);
      search.value = f.term;
      level.value = String(f.level);
      open.checked = f.open;
    } catch {
      byId('warning').textContent = 'Не удалось прочитать сохранённые данные.';
    }
  }

  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      byId('warning').textContent = '';
    } catch {
      byId('warning').textContent = 'Изменения доступны только до перезагрузки.';
    }
  }

  function element(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  }

  function item(row) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    li.dataset.level = row.level;
    const info = document.createElement('div');
    info.append(element('code', row.id), element('strong', row.title));
    const button = element('button', 'Проверено');
    button.dataset.action = 'ack';
    button.setAttribute('aria-label', 'Проверено · ' + row.id);
    button.setAttribute('aria-pressed', String(acked.has(row.id)));
    li.append(element('span', 'Уровень ' + row.level), info, button);
    return li;
  }

  function render() {
    const visible = Incidents.select(rows, filters(), [...acked]);
    byId('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    undo.disabled = !history.length;
    const empty = byId('empty');
    empty.hidden = visible.length > 0;
    empty.textContent = rows.length ? 'По этим фильтрам ничего не найдено.' :
      'Вставьте снимок, чтобы начать разбор.';
    const fragment = document.createDocumentFragment();
    for (const row of visible) fragment.append(item(row));
    list.replaceChildren(fragment);
  }

  function update() {
    render();
    save();
  }

  byId('apply').addEventListener('click', () => {
    const next = Incidents.parse(byId('draft').value);
    const rejected = !next.rows.length && next.invalid > 0;
    byId('notice').textContent = rejected ?
      next.invalid + '. Снимок отклонён. Проверьте формат данных.' : String(next.invalid);
    if (rejected) return;
    const revisions = new Map(rows.map(r => [r.id, r.rev]));
    rows = next.rows;
    acked = new Set(rows.filter(r => acked.has(r.id) && revisions.get(r.id) === r.rev)
      .map(r => r.id));
    history.length = 0;
    update();
  });

  function toggle(id) {
    if (acked.has(id)) acked.delete(id);
    else acked.add(id);
    update();
  }

  list.addEventListener('click', event => {
    const button = event.target.closest('button[data-action="ack"]');
    if (!button) return;
    const li = button.closest('[data-id]');
    const index = Array.from(list.children).indexOf(li);
    history.push(li.dataset.id);
    toggle(li.dataset.id);
    const next = list.children[index] || list.lastElementChild;
    (next?.querySelector('button') || undo).focus();
  });
  undo.addEventListener('click', () => {
    if (history.length) toggle(history.pop());
    if (undo.disabled) search.focus();
  });
  search.addEventListener('input', update);
  level.addEventListener('change', update);
  open.addEventListener('change', update);
  restore();
  render();
})();
