(() => {
  'use strict';

  const { parse, select } = globalThis.Incidents;
  const byId = id => document.getElementById(id);
  const search = byId('search');
  const level = byId('level');
  const open = byId('open');
  const list = byId('list');
  const undo = byId('undo');
  const notice = byId('notice');
  const key = 'smena.incidents.v1';
  const history = [];
  let rows = [];
  let acked = new Set();

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function save() {
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      byId('storage').textContent = '';
    } catch {
      byId('storage').textContent = 'Не удалось сохранить изменения в браузере. При перезагрузке они могут потеряться.';
    }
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
          typeof f.term !== 'string' || typeof f.open !== 'boolean' ||
          ![0, 1, 2, 3].includes(f.level)) return;

      // Reuse the snapshot validator even for data read from this browser.
      const restored = parse(saved.rows.map(row => JSON.stringify(row)).join('\n'));
      if (restored.invalid || restored.rows.length !== saved.rows.length) return;
      const ids = new Set(restored.rows.map(row => row.id));
      if (!saved.acked.every(id => ids.has(id))) return;
      rows = restored.rows;
      acked = new Set(saved.acked);
      search.value = f.term;
      level.value = String(f.level);
      open.checked = f.open;
    } catch {
      byId('storage').textContent = 'Не удалось прочитать сохранённую очередь.';
    }
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function item(row, index) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    const details = document.createElement('div');
    const meta = element('div', '', 'meta');
    meta.append(element('span', 'Уровень ' + row.level, 'badge l' + row.level),
      element('code', row.id), element('span', new Date(row.ts * 1000).toLocaleString('ru-RU')));
    details.append(meta, element('div', row.title, 'title'));
    const marked = acked.has(row.id);
    const button = element('button', marked ? '✓ Отмечено' : 'Отметить');
    button.type = 'button';
    button.dataset.action = 'ack';
    button.setAttribute('aria-pressed', String(marked));
    button.setAttribute('aria-label', 'Отметить инцидент ' + row.id);
    button.addEventListener('click', () => {
      history.push(row.id);
      toggle(row.id);
      const buttons = list.querySelectorAll('button');
      (buttons[index] || buttons[index - 1] || undo).focus();
    });
    li.append(details, button);
    return li;
  }

  function render() {
    const visible = select(rows, filters(), [...acked]);
    byId('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    list.replaceChildren(...visible.map(item));
    undo.disabled = !history.length;
    byId('empty').hidden = visible.length > 0;
    byId('emptyTitle').textContent = rows.length ? 'Нет совпадений' : 'Очередь пуста';
    byId('emptyHint').textContent = rows.length
      ? 'Измените запрос или фильтры.'
      : 'Вставьте снимок и нажмите «Применить снимок».';
  }

  function update() {
    render();
    save();
  }

  function toggle(id) {
    if (acked.has(id)) acked.delete(id);
    else acked.add(id);
    update();
  }

  byId('apply').addEventListener('click', () => {
    const result = parse(byId('draft').value);
    if (!result.rows.length && result.invalid > 0) {
      notice.className = 'rejected';
      notice.textContent = result.invalid + '. Снимок отклонён. Очередь сохранена.';
      return;
    }
    notice.className = '';
    notice.textContent = String(result.invalid);
    const previous = new Map(rows.map(row => [row.id, row.rev]));
    rows = result.rows;
    acked = new Set(rows.filter(row => acked.has(row.id) && previous.get(row.id) === row.rev)
      .map(row => row.id));
    history.length = 0;
    update();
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
