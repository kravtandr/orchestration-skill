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
  const key = 'incident-triage.solo2.a.v1';
  const history = [];
  let rows = [];
  let acked = new Set();

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function storageWarning() {
    byId('storage').textContent = 'Хранилище недоступно. Изменения могут не сохраниться.';
  }

  function restore() {
    search.value = '';
    level.value = '0';
    open.checked = false;
    let raw;
    try {
      raw = localStorage.getItem(key);
    } catch {
      storageWarning();
      return;
    }
    if (!raw) return;
    try {
      const saved = JSON.parse(raw);
      const f = saved.filters;
      if (!Array.isArray(saved.rows) || !Array.isArray(saved.acked) ||
          typeof f?.term !== 'string' || ![0, 1, 2, 3].includes(f.level) ||
          typeof f.open !== 'boolean') return;
      const result = parse(saved.rows.map(row => JSON.stringify(row)).join('\n'));
      const ids = new Set(result.rows.map(row => row.id));
      if (result.invalid || ids.size !== saved.rows.length ||
          !saved.acked.every(id => ids.has(id))) return;
      rows = result.rows;
      acked = new Set(saved.acked);
      search.value = f.term;
      level.value = String(f.level);
      open.checked = f.open;
    } catch {
      // A damaged snapshot must not prevent a fresh import.
    }
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function toggle(id) {
    if (acked.has(id)) acked.delete(id);
    else acked.add(id);
  }

  function item(row, index) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    const info = document.createElement('div');
    const badge = element('span', 'Уровень ' + row.level);
    badge.className = 'l' + row.level;
    info.append(badge, element('code', row.id), element('strong', row.title),
      element('small', new Date(row.ts * 1000).toLocaleString('ru-RU') + ' · Версия ' + row.rev));
    const marked = acked.has(row.id);
    const button = element('button', marked ? '✓ Отмечено' : 'Отметить');
    button.dataset.action = 'ack';
    button.setAttribute('aria-pressed', String(marked));
    button.setAttribute('aria-label', 'Отметить инцидент ' + row.id);
    button.addEventListener('click', () => {
      history.push(row.id);
      toggle(row.id);
      update();
      const next = list.children[Math.min(index, list.children.length - 1)];
      (next?.querySelector('button') || undo).focus();
    });
    li.append(info, button);
    return li;
  }

  function render() {
    const visible = select(rows, filters(), [...acked]);
    byId('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    undo.disabled = history.length === 0;
    const empty = byId('empty');
    empty.hidden = visible.length > 0;
    empty.textContent = rows.length ? 'По этим фильтрам ничего не найдено.' :
      'Список пуст. Примените снимок событий.';
    const fragment = document.createDocumentFragment();
    visible.forEach((row, index) => fragment.append(item(row, index)));
    list.replaceChildren(fragment);
  }

  function update() {
    render();
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      byId('storage').textContent = '';
    } catch {
      storageWarning();
    }
  }

  byId('apply').addEventListener('click', () => {
    const result = parse(byId('draft').value);
    const reject = !result.rows.length && result.invalid > 0;
    notice.className = reject ? 'error' : '';
    if (reject) {
      notice.textContent = 'Снимок отклонён. Нет активных событий. Ошибок: ' + result.invalid;
      return;
    }
    const prior = new Map(rows.map(row => [row.id, row.rev]));
    rows = result.rows;
    acked = new Set(rows.filter(row => acked.has(row.id) && prior.get(row.id) === row.rev)
      .map(row => row.id));
    history.length = 0;
    notice.textContent = 'Ошибок: ' + result.invalid;
    update();
  });
  undo.addEventListener('click', () => {
    if (!history.length) return;
    toggle(history.pop());
    update();
  });
  search.addEventListener('input', update);
  level.addEventListener('change', update);
  open.addEventListener('change', update);
  restore();
  render();
})();
