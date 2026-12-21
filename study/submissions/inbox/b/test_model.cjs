/*
 * test_model.cjs — локальные регрессионные тесты для model.js.
 *
 * Запуск:  node --test test_model.cjs
 * Зависимости только из стандартной библиотеки Node (node:test, node:assert).
 */
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const Incidents = require('./model.js');

// ---------------------------------------------------------------------------
// Вспомогательные функции
// ---------------------------------------------------------------------------

function line(obj) {
  return JSON.stringify(obj);
}

function live(id, rev, ts, level, title, extra) {
  const event = { id, rev, ts, level, title };
  if (extra) {
    Object.assign(event, extra);
  }
  return event;
}

function tombstone(id, rev) {
  return { id, rev, deleted: true };
}

// ---------------------------------------------------------------------------
// Incidents.parse — базовый разбор
// ---------------------------------------------------------------------------

test('parse: пустая строка даёт пустые rows и invalid=0', () => {
  const res = Incidents.parse('');
  assert.deepStrictEqual(res, { rows: [], invalid: 0 });
});

test('parse: только пробельные строки игнорируются и не считаются invalid', () => {
  const res = Incidents.parse('\n   \n\t\n  \n');
  assert.deepStrictEqual(res, { rows: [], invalid: 0 });
});

test('parse: одно валидное событие, title обрезан, лишние поля отброшены', () => {
  const text = line({ id: 'INC-1', rev: 2, ts: 1700000000, level: 2, title: '  авария  ', note: 'x', owner: 'y' });
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
  assert.deepStrictEqual(res.rows[0], {
    id: 'INC-1',
    rev: 2,
    ts: 1700000000,
    level: 2,
    title: 'авария'
  });
  // Ровно пять ключей, без лишних.
  assert.deepStrictEqual(Object.keys(res.rows[0]).sort(), ['id', 'level', 'rev', 'title', 'ts']);
});

test('parse: CRLF и LF обрабатываются одинаково', () => {
  const a = line(live('x1', 1, 10, 1, 't'));
  const b = line(live('x2', 1, 20, 1, 't'));
  const lf = Incidents.parse([a, b].join('\n'));
  const crlf = Incidents.parse([a, b].join('\r\n'));
  assert.deepStrictEqual(lf, crlf);
  assert.strictEqual(lf.invalid, 0);
  assert.strictEqual(lf.rows.length, 2);
});

// ---------------------------------------------------------------------------
// Incidents.parse — валидность и подсчёт invalid
// ---------------------------------------------------------------------------

test('parse: повреждённый JSON считается invalid', () => {
  const res = Incidents.parse('не json\n' + line(live('ok', 1, 0, 1, 't')));
  assert.strictEqual(res.invalid, 1);
  assert.strictEqual(res.rows.length, 1);
});

test('parse: не-объект (число, строка, массив) считается invalid', () => {
  const res = Incidents.parse(['123', '"str"', '[1,2]', 'null', 'true'].join('\n'));
  assert.strictEqual(res.invalid, 5);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: невалидный id считается invalid', () => {
  const bad = [
    live('', 1, 0, 1, 't'),                 // пустой id
    live('has space', 1, 0, 1, 't'),        // пробел
    live('has.dot', 1, 0, 1, 't'),          // точка
    live('x'.repeat(65), 1, 0, 1, 't'),     // длиннее 64
    live(123, 1, 0, 1, 't')                 // id не строка
  ];
  const res = Incidents.parse(bad.map(line).join('\n'));
  assert.strictEqual(res.invalid, 5);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: граница id в 64 символа допустима', () => {
  const id = 'a'.repeat(64);
  const res = Incidents.parse(line(live(id, 1, 0, 1, 't')));
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
});

test('parse: невалидный rev считается invalid', () => {
  const bad = [
    live('x', 0, 0, 1, 't'),                       // rev < 1
    live('x', -1, 0, 1, 't'),                      // отрицательный
    live('x', 2147483648, 0, 1, 't'),              // > INT32_MAX
    live('x', 1.5, 0, 1, 't'),                     // не целое
    live('x', '1', 0, 1, 't')                      // строка
  ];
  const res = Incidents.parse(bad.map(line).join('\n'));
  assert.strictEqual(res.invalid, 5);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: невалидный ts/level/title считается invalid', () => {
  const bad = [
    { id: 'x', rev: 1, ts: -1, level: 1, title: 't' },        // ts < 0
    { id: 'x', rev: 1, ts: 2147483648, level: 1, title: 't' },// ts > max
    { id: 'x', rev: 1, ts: 0, level: 0, title: 't' },         // level < 1
    { id: 'x', rev: 1, ts: 0, level: 4, title: 't' },         // level > 3
    { id: 'x', rev: 1, ts: 0, level: 1, title: '' },          // пустой title
    { id: 'x', rev: 1, ts: 0, level: 1, title: '   ' },       // title из пробелов
    { id: 'x', rev: 1, ts: 0, level: 1, title: 42 },          // title не строка
    { id: 'x', rev: 1, level: 1, title: 't' },                // нет ts
    { id: 'x', rev: 1, ts: 0, title: 't' }                    // нет level
  ];
  const res = Incidents.parse(bad.map(line).join('\n'));
  assert.strictEqual(res.invalid, bad.length);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: deleted присутствует, но не true/false — invalid', () => {
  const bad = [
    { id: 'x', rev: 1, ts: 0, level: 1, title: 't', deleted: 'yes' },
    { id: 'x', rev: 1, ts: 0, level: 1, title: 't', deleted: 0 },
    { id: 'x', rev: 1, ts: 0, level: 1, title: 't', deleted: null }
  ];
  const res = Incidents.parse(bad.map(line).join('\n'));
  assert.strictEqual(res.invalid, bad.length);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: deleted=false допустимо и событие остаётся живым', () => {
  const res = Incidents.parse(line({ id: 'x', rev: 1, ts: 0, level: 1, title: 't', deleted: false }));
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
});

// ---------------------------------------------------------------------------
// Incidents.parse — надгробия (tombstones)
// ---------------------------------------------------------------------------

test('parse: надгробие с только id+rev валидно и отбрасывается из rows', () => {
  const res = Incidents.parse(line(tombstone('gone', 7)));
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: надгробие с меньшим rev не удаляет живое событие', () => {
  const text = [
    line(live('x', 5, 100, 1, 'live')),
    line(tombstone('x', 2))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
  assert.strictEqual(res.rows[0].id, 'x');
  assert.strictEqual(res.rows[0].rev, 5);
});

test('parse: надгробие с равным rev побеждает и удаляет событие (последняя строка)', () => {
  const text = [
    line(live('x', 2, 100, 1, 'live')),
    line(tombstone('x', 2))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 0);
});

test('parse: снимок только из надгробий очищает доску', () => {
  const text = [line(tombstone('a', 1)), line(tombstone('b', 2))].join('\n');
  const res = Incidents.parse(text);
  assert.deepStrictEqual(res, { rows: [], invalid: 0 });
});

// ---------------------------------------------------------------------------
// Incidents.parse — разрешение по rev
// ---------------------------------------------------------------------------

test('parse: побеждает наибольший rev, старый rev не добавляет invalid', () => {
  const text = [
    line(live('x', 1, 100, 1, 'old')),
    line(live('x', 9, 200, 1, 'new')),
    line(live('x', 3, 150, 1, 'middle'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
  assert.strictEqual(res.rows[0].rev, 9);
  assert.strictEqual(res.rows[0].title, 'new');
});

test('parse: при равном rev побеждает последняя валидная строка', () => {
  const text = [
    line(live('x', 2, 100, 1, 'first')),
    line(live('x', 2, 300, 1, 'second'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
  assert.strictEqual(res.rows[0].title, 'second');
  assert.strictEqual(res.rows[0].ts, 300);
});

test('parse: повтор одного и того же события не добавляет invalid', () => {
  const repeated = line(live('x', 4, 100, 1, 't'));
  const res = Incidents.parse([repeated, repeated, repeated].join('\n'));
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 1);
});

test('parse: разные id разрешаются независимо', () => {
  const text = [
    line(live('a', 1, 10, 1, 'A')),
    line(live('b', 5, 20, 2, 'B')),
    line(live('a', 2, 30, 1, 'A2'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.strictEqual(res.invalid, 0);
  assert.strictEqual(res.rows.length, 2);
  const byId = Object.fromEntries(res.rows.map((r) => [r.id, r]));
  assert.strictEqual(byId['a'].rev, 2);
  assert.strictEqual(byId['b'].rev, 5);
});

// ---------------------------------------------------------------------------
// Incidents.parse — сортировка
// ---------------------------------------------------------------------------

test('parse: сортировка по level по возрастанию', () => {
  const text = [
    line(live('c', 1, 1, 3, 'c')),
    line(live('a', 1, 1, 1, 'a')),
    line(live('b', 1, 1, 2, 'b'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.deepStrictEqual(res.rows.map((r) => r.level), [1, 2, 3]);
});

test('parse: при равном level сортировка по ts по убыванию', () => {
  const text = [
    line(live('a', 1, 100, 1, 'a')),
    line(live('b', 1, 300, 1, 'b')),
    line(live('c', 1, 200, 1, 'c'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.deepStrictEqual(res.rows.map((r) => r.ts), [300, 200, 100]);
});

test('parse: при равном level и ts сортировка по id в порядке кодовых единиц JS', () => {
  // Кодовые единицы: 'B'(66) < 'Z'(90) < 'a'(97). Не locale-порядок.
  const text = [
    line(live('Z', 1, 500, 1, 'z')),
    line(live('a', 1, 500, 1, 'a')),
    line(live('B', 1, 500, 1, 'b'))
  ].join('\n');
  const res = Incidents.parse(text);
  assert.deepStrictEqual(res.rows.map((r) => r.id), ['B', 'Z', 'a']);
});

test('parse: полный порядок сортировки level asc, ts desc, id asc', () => {
  const text = [
    line(live('l3-old', 1, 10, 3, 'x')),
    line(live('l1-b', 1, 10, 1, 'x')),
    line(live('l1-a', 1, 10, 1, 'x')),
    line(live('l2-mid', 1, 99, 2, 'x')),
    line(live('l1-a2', 1, 50, 1, 'x'))
  ].join('\n');
  const res = Incidents.parse(text);
  // level 1: ts desc -> l1-a2(50), l1-a(10), l1-b(10); при равном ts id asc -> l1-a < l1-b
  // level 2: l2-mid
  // level 3: l3-old
  assert.deepStrictEqual(res.rows.map((r) => r.id), ['l1-a2', 'l1-a', 'l1-b', 'l2-mid', 'l3-old']);
});

// ---------------------------------------------------------------------------
// Incidents.select
// ---------------------------------------------------------------------------

function sampleRows() {
  return [
    { id: 'a1', rev: 1, ts: 100, level: 1, title: 'Alpha server' },
    { id: 'b2', rev: 1, ts: 200, level: 2, title: 'Beta database' },
    { id: 'c3', rev: 1, ts: 300, level: 3, title: 'Gamma cache' }
  ];
}

test('select: пустой term матчит всё', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: '', level: 0, open: false }, []);
  assert.strictEqual(res.length, 3);
});

test('select: term ищется в title без учёта регистра', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: 'SERVER', level: 0, open: false }, []);
  assert.deepStrictEqual(res.map((r) => r.id), ['a1']);
});

test('select: term ищется в id', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: 'B2', level: 0, open: false }, []);
  assert.deepStrictEqual(res.map((r) => r.id), ['b2']);
});

test('select: term матчит title ИЛИ id', () => {
  const rows = [
    { id: 'match-id', rev: 1, ts: 1, level: 1, title: 'zzz' },
    { id: 'other', rev: 1, ts: 2, level: 1, title: 'has match-id inside' }
  ];
  const res = Incidents.select(rows, { term: 'match-id', level: 0, open: false }, []);
  assert.deepStrictEqual(res.map((r) => r.id).sort(), ['match-id', 'other']);
});

test('select: term обрезается перед поиском', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: '   alpha   ', level: 0, open: false }, []);
  assert.deepStrictEqual(res.map((r) => r.id), ['a1']);
});

test('select: level 0 возвращает все, level N — точное совпадение', () => {
  const rows = sampleRows();
  assert.strictEqual(Incidents.select(rows, { term: '', level: 0, open: false }, []).length, 3);
  assert.deepStrictEqual(Incidents.select(rows, { term: '', level: 2, open: false }, []).map((r) => r.id), ['b2']);
});

test('select: open=true скрывает подтверждённые', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: '', level: 0, open: true }, ['a1', 'c3']);
  assert.deepStrictEqual(res.map((r) => r.id), ['b2']);
});

test('select: все предикаты применяются вместе (AND)', () => {
  const rows = [
    { id: 'p1', rev: 1, ts: 1, level: 1, title: 'disk full' },
    { id: 'p2', rev: 1, ts: 2, level: 2, title: 'disk slow' },
    { id: 'p3', rev: 1, ts: 3, level: 1, title: 'net down' }
  ];
  const res = Incidents.select(rows, { term: 'disk', level: 1, open: true }, ['p1']);
  // term 'disk' -> p1,p2; level 1 -> p1,p3; open hides acked p1 => остаётся p3? 
  // p1: disk+level1+acked -> скрыт (open). p2: disk+level2 -> level не совпал. p3: level1 но не disk.
  assert.deepStrictEqual(res.map((r) => r.id), []);
});

test('select: сохраняет порядок входных строк и возвращает новый массив', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: '', level: 0, open: false }, []);
  assert.notStrictEqual(res, rows);
  assert.deepStrictEqual(res.map((r) => r.id), ['a1', 'b2', 'c3']);
});

test('select: не мутирует rows и acked', () => {
  const rows = sampleRows();
  const acked = ['a1'];
  const rowsBefore = JSON.stringify(rows);
  const ackedBefore = JSON.stringify(acked);
  Incidents.select(rows, { term: 'a', level: 1, open: true }, acked);
  assert.strictEqual(JSON.stringify(rows), rowsBefore);
  assert.strictEqual(JSON.stringify(acked), ackedBefore);
});

test('select: acked содержит только точные id, лишние типы игнорируются', () => {
  const rows = sampleRows();
  const res = Incidents.select(rows, { term: '', level: 0, open: true }, ['a1', 42, null, 'a1']);
  assert.deepStrictEqual(res.map((r) => r.id), ['b2', 'c3']);
});

// ---------------------------------------------------------------------------
// Интеграция parse -> select
// ---------------------------------------------------------------------------

test('интеграция: parse затем select фильтрует и сохраняет порядок', () => {
  const text = [
    line(live('srv-1', 1, 100, 1, 'Web server down')),
    line(live('srv-2', 1, 200, 2, 'Web server slow')),
    line(live('db-1', 1, 300, 3, 'Database fail'))
  ].join('\n');
  const { rows, invalid } = Incidents.parse(text);
  assert.strictEqual(invalid, 0);
  const visible = Incidents.select(rows, { term: 'web', level: 0, open: true }, ['srv-2']);
  assert.deepStrictEqual(visible.map((r) => r.id), ['srv-1']);
});