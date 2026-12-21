(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const search = byId('search');
  const level = byId('level');
  const open = byId('open');
  const list = byId('list');
  const undo = byId('undo');
  const notice = byId('notice');
  const key = 'pulse.incidents.v1';
  const history = [];
  let rows = [];
  let acked = new Set();

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function restore() {
    search.value = '';
    level.value = '0';
    open.checked = false;
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return;
      const saved = JSON.parse(raw);
      const f = saved.filters;
      if (!Array.isArray(saved.rows) || !Array.isArray(saved.acked) ||
          typeof f.term !== 'string' || ![0, 1, 2, 3].includes(f.level) ||
          typeof f.open !== 'boolean') throw new Error();

      const parsed = Incidents.parse(saved.rows.map(row => JSON.stringify(row)).join('\n'));
      const ids = new Set(parsed.rows.map(row => row.id));
      if (parsed.invalid || parsed.rows.length !== saved.rows.length ||
          !saved.acked.every(id => ids.has(id))) throw new Error();

      rows = parsed.rows;
      acked = new Set(saved.acked);
      search.value = f.term;
      level.value = String(f.level);
      open.checked = f.open;
    } catch {
      byId('storage').textContent = 'Не удалось восстановить данные из локального хранилища.';
    }
  }

  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      byId('storage').textContent = '';
    } catch {
      byId('storage').textContent = 'Изменения доступны в этой вкладке. Сохранить их на устройстве не удалось.';
    }
  }

  function item(row) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    const badge = document.createElement('span');
    badge.className = 'badge level' + row.level;
    badge.textContent = 'Уровень ' + row.level;

    const details = document.createElement('div');
    details.className = 'details';
    const id = document.createElement('code');
    id.textContent = row.id;
    const title = document.createElement('div');
    title.className = 'title';
    title.textContent = row.title;
    details.append(id, title);

    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.action = 'ack';
    const pressed = acked.has(row.id);
    button.setAttribute('aria-pressed', String(pressed));
    button.textContent = pressed ? 'Подтверждено' : 'Подтвердить';
    button.setAttribute('aria-label', button.textContent + ' ' + row.id);
    button.addEventListener('click', () => {
      const index = Array.prototype.indexOf.call(list.children, li);
      history.push(row.id);
      toggle(row.id);
      const next = list.children[index] || list.lastElementChild;
      (next ? next.querySelector('button') : open).focus();
    });
    li.append(badge, details, button);
    return li;
  }

  function render() {
    const visible = Incidents.select(rows, filters(), [...acked]);
    byId('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    undo.disabled = history.length === 0;
    const fragment = document.createDocumentFragment();
    for (const row of visible) fragment.append(item(row));
    list.replaceChildren(fragment);
    byId('empty').hidden = visible.length > 0;
    byId('empty-title').textContent = rows.length ? 'Совпадений нет' : 'Очередь пуста';
    byId('empty-help').textContent = rows.length
      ? 'Измените запрос или фильтры.'
      : 'Вставьте снимок и нажмите «Применить снимок».';
  }

  function update() {
    render();
    save();
  }

  function toggle(id) {
    if (!acked.delete(id)) acked.add(id);
    update();
  }

  byId('apply').addEventListener('click', () => {
    const parsed = Incidents.parse(byId('draft').value);
    const rejected = parsed.rows.length === 0 && parsed.invalid > 0;
    byId('invalid-label').hidden = rejected;
    notice.classList.toggle('error', rejected);
    if (rejected) {
      notice.textContent = 'Снимок отклонён. Ошибочных строк — ' + parsed.invalid + '. Очередь сохранена.';
      return;
    }

    const previous = new Map(rows.map(row => [row.id, row.rev]));
    rows = parsed.rows;
    acked = new Set(rows.filter(row => acked.has(row.id) && previous.get(row.id) === row.rev)
      .map(row => row.id));
    history.length = 0;
    notice.textContent = String(parsed.invalid);
    update();
  });

  undo.addEventListener('click', () => {
    if (history.length) toggle(history.pop());
  });
  search.addEventListener('input', update);
  level.addEventListener('change', update);
  open.addEventListener('change', update);
  restore();
  render();
})();
