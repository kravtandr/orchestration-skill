(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const key = 'incident-triage.solo3.a.v1';
  const search = get('search');
  const level = get('level');
  const open = get('open');
  const list = get('list');
  const undo = get('undo');
  const history = [];
  let rows = [];
  let acked = new Set();

  function filters() {
    return { term: search.value, level: Number(level.value), open: open.checked };
  }

  function restore() {
    const raw = localStorage.getItem(key);
    if (raw === null) return;
    const saved = JSON.parse(raw);
    const f = saved.filters;
    if (!Array.isArray(saved.rows) || !Array.isArray(saved.acked) ||
        typeof f?.term !== 'string' || ![0, 1, 2, 3].includes(f.level) ||
        typeof f.open !== 'boolean') return;
    const parsed = Incidents.parse(saved.rows.map(row => JSON.stringify(row)).join('\n'));
    const ids = new Set(parsed.rows.map(row => row.id));
    if (parsed.invalid || ids.size !== saved.rows.length || saved.acked.some(id => !ids.has(id))) return;
    rows = parsed.rows;
    acked = new Set(saved.acked);
    search.value = f.term;
    level.value = String(f.level);
    open.checked = f.open;
  }

  function update() {
    render();
    try {
      localStorage.setItem(key, JSON.stringify({ rows, acked: [...acked], filters: filters() }));
      get('storage').textContent = '';
    } catch {
      get('storage').textContent = 'Не удалось сохранить изменения в браузере.';
    }
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function item(row) {
    const li = document.createElement('li');
    li.dataset.id = row.id;
    li.dataset.level = row.level;
    const info = document.createElement('div');
    const time = new Date(row.ts * 1000).toLocaleString('ru-RU');
    info.append(element('code', row.id), element('h3', row.title), element('small', time));
    const pressed = acked.has(row.id);
    const button = element('button', pressed ? '✓ Отмечен' : 'Отметить');
    button.dataset.action = 'ack';
    button.setAttribute('aria-pressed', String(pressed));
    button.setAttribute('aria-label', 'Отметить инцидент ' + row.id);
    li.append(element('span', 'Уровень ' + row.level), info, button);
    return li;
  }

  function render() {
    const visible = Incidents.select(rows, filters(), [...acked]);
    get('summary').textContent = [visible.length, rows.length, rows.length - acked.size].join('/');
    undo.disabled = !history.length;
    const fragment = document.createDocumentFragment();
    for (const row of visible) fragment.append(item(row));
    list.replaceChildren(fragment);
    get('empty').textContent = visible.length ? '' : rows.length
      ? 'Нет совпадений. Измените поиск или фильтры.'
      : 'Список пуст. Вставьте снимок и нажмите «Применить снимок».';
  }

  get('apply').addEventListener('click', () => {
    const next = Incidents.parse(get('draft').value);
    if (!next.rows.length && next.invalid) {
      get('notice-label').textContent = '';
      get('notice').textContent = 'Снимок отклонён. Нет активных записей, строк с ошибками — ' + next.invalid;
      return;
    }
    const revisions = new Map(rows.map(row => [row.id, row.rev]));
    rows = next.rows;
    acked = new Set(rows.filter(row => acked.has(row.id) && revisions.get(row.id) === row.rev)
      .map(row => row.id));
    history.length = 0;
    get('notice-label').textContent = 'Строк с ошибками';
    get('notice').textContent = String(next.invalid);
    update();
  });

  function toggle(id) {
    if (!acked.delete(id)) acked.add(id);
    update();
  }

  list.addEventListener('click', event => {
    const button = event.target.closest('button[data-action="ack"]');
    if (!button) return;
    const id = button.closest('[data-id]').dataset.id;
    const index = [...list.querySelectorAll('button')].indexOf(button);
    history.push(id);
    toggle(id);
    const buttons = list.querySelectorAll('button');
    (buttons[index] || buttons[index - 1] || undo).focus();
  });
  undo.addEventListener('click', () => {
    if (history.length) toggle(history.pop());
    if (undo.disabled) (list.querySelector('button') || search).focus();
  });
  search.addEventListener('input', update);
  level.addEventListener('change', update);
  open.addEventListener('change', update);
  try {
    restore();
  } catch {
    get('storage').textContent = 'Не удалось прочитать сохранённые данные.';
  }
  render();
})();
