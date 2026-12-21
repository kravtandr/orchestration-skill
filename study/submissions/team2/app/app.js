(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const search = byId('search');
  const level = byId('level');
  const open = byId('open');
  const undo = byId('undo');
  const notice = byId('notice');
  const list = byId('list');
  const key = 'incident-triage.v1';
  let rows = [];
  let acked = new Set();
  const history = [];

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      byId('storage').textContent = '';
    } catch {
      byId('storage').textContent = 'Не удалось сохранить изменения. После перезагрузки они могут потеряться.';
    }
  }

  function restore() {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return;
      const saved = JSON.parse(raw);
      const f = saved.filters;
      if (!Array.isArray(saved.rows) || !Array.isArray(saved.acked) ||
          typeof f?.term !== 'string' || ![0, 1, 2, 3].includes(f.level) ||
          typeof f.open !== 'boolean') return;

      const snapshot = saved.rows.map(row => JSON.stringify(row)).join('\n');
      const parsed = Incidents.parse(snapshot);
      const ids = new Set(parsed.rows.map(row => row.id));
      if (parsed.invalid || parsed.rows.length !== saved.rows.length ||
          !saved.acked.every(id => ids.has(id))) return;

      rows = parsed.rows;
      acked = new Set(saved.acked);
      search.value = f.term;
      level.value = String(f.level);
      open.checked = f.open;
    } catch {
      byId('storage').textContent = 'Не удалось загрузить сохранённые данные.';
    }
  }

  function item(row) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    const details = document.createElement('div');
    details.className = 'details';
    const badge = document.createElement('span');
    badge.className = 'badge l' + row.level;
    badge.textContent = 'Уровень ' + row.level;
    const id = document.createElement('code');
    id.textContent = row.id;
    const title = document.createElement('strong');
    title.dir = 'auto';
    title.textContent = row.title;
    details.append(badge, id, title);

    const button = document.createElement('button');
    button.dataset.action = 'ack';
    button.setAttribute('aria-pressed', String(acked.has(row.id)));
    button.setAttribute('aria-label', (acked.has(row.id) ? 'Отмечено' : 'Отметить') + ' — ' + row.id);
    button.textContent = acked.has(row.id) ? '✓ Отмечено' : 'Отметить';
    li.append(details, button);
    return li;
  }

  function render() {
    const visible = Incidents.select(rows, filters(), [...acked]);
    const fragment = document.createDocumentFragment();
    for (const row of visible) fragment.append(item(row));
    list.replaceChildren(fragment);
    byId('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    byId('empty').hidden = visible.length > 0;
    byId('empty-title').textContent = rows.length ? 'Совпадений нет' : 'Список пуст';
    byId('empty-help').textContent = rows.length
      ? 'Измените запрос или фильтры.'
      : 'Примените снимок событий, чтобы начать разбор.';
    undo.disabled = !history.length;
  }

  function update() {
    render();
    save();
  }

  byId('apply').addEventListener('click', () => {
    const parsed = Incidents.parse(byId('draft').value);
    const rejected = !parsed.rows.length && parsed.invalid > 0;
    notice.classList.toggle('error', rejected);
    if (rejected) {
      notice.textContent = parsed.invalid + '. Снимок отклонён. Список сохранён без изменений.';
      return;
    }
    notice.textContent = String(parsed.invalid);
    const revisions = new Map(rows.map(row => [row.id, row.rev]));
    acked = new Set(parsed.rows
      .filter(row => acked.has(row.id) && revisions.get(row.id) === row.rev)
      .map(row => row.id));
    rows = parsed.rows;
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
    const li = button.parentElement;
    const index = Array.prototype.indexOf.call(list.children, li);
    history.push(li.dataset.id);
    toggle(li.dataset.id);
    const next = list.children[index] || list.lastElementChild;
    (next ? next.querySelector('button') : undo).focus();
  });

  undo.addEventListener('click', () => {
    if (!history.length) return;
    toggle(history.pop());
    if (undo.disabled) (list.querySelector('button') || open).focus();
  });

  search.addEventListener('input', update);
  level.addEventListener('change', update);
  open.addEventListener('change', update);
  restore();
  render();
})();
