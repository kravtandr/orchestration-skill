'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const api = require('./model.js');
const { parse, select } = api;
const row = { id: 'A', rev: 1, ts: 0, level: 1, title: 'Сбой' };
const lines = events => events.map(event => JSON.stringify(event)).join('\r\n');

test('exports and whitespace', () => {
  assert.equal(api, globalThis.Incidents);
  assert.deepEqual(parse(' \r\n\t\n'), { rows: [], invalid: 0 });
  assert.deepEqual(parse('{\nnull\n[]\n42\n"str"\ntrue\n{}'), { rows: [], invalid: 7 });
});

test('bounds, strict types and canonical fields', () => {
  const max = { ...row, id: '_-9a'.repeat(16), rev: 2147483647, ts: 2147483647, level: 3 };
  const invalid = [];
  for (const [field, values] of Object.entries({
    id: ['', 1, 'é', 'A\n', 'a.b', 'a'.repeat(65)],
    rev: [0, 2147483648, 1.2, '2', true],
    ts: [-1, 2147483648, 1.2, '0', false],
    level: [0, 4, 1.2, '1', true],
    title: ['', ' \t', 1, false, []],
    deleted: ['true', 0, 1]
  })) {
    for (const value of [...values, null, ...(field === 'deleted' ? [] : [undefined])])
      invalid.push({ ...row, [field]: value });
  }
  assert.deepEqual(parse(lines([{ ...row, deleted: false, title: ' Сбой\t', extra: 1 }, max, ...invalid])),
    { rows: [row, max], invalid: invalid.length });
});

test('numeric revisions, invalid newer lines, deletes and equal revision ties', () => {
  const latest = { ...row, rev: 10 };
  const del = { id: 'A', rev: 10, deleted: true };
  assert.deepEqual(parse(lines([latest, latest, { ...row, rev: 9 }, { ...row, rev: 11, title: null }])),
    { rows: [latest], invalid: 1 });
  assert.deepEqual(parse(lines([latest, del, row])), { rows: [], invalid: 0 });
  assert.deepEqual(parse(lines([del, latest, { ...latest, title: 'new' }])),
    { rows: [{ ...latest, title: 'new' }], invalid: 0 });
});

test('priority, descending timestamp and code unit id order', () => {
  const ids = ['a', '_', 'Z', '__proto__', 'constructor', 'A', '-'];
  const result = parse(lines([...ids.map(id => ({ ...row, id })),
    { ...row, id: 'first', ts: 1 }, { ...row, id: 'last', level: 2, ts: 100 }]));
  assert.deepEqual(result.rows.map(r => r.id),
    ['first', '-', 'A', 'Z', '_', '__proto__', 'a', 'constructor', 'last']);
});

test('literal search, exact acknowledgments, combined filters and purity', () => {
  const rows = Object.freeze([row, { ...row, id: 'a', title: 'Ошибка [.*]' },
    { ...row, id: 'ABC', level: 2 }].map(Object.freeze));
  const acked = Object.freeze(['A']);
  const all = Object.freeze({ term: '', level: 0, open: false });
  const result = select(rows, all, acked);
  assert.notEqual(result, rows);
  assert.deepEqual(result, rows);
  assert.deepEqual(select(rows, { ...all, term: ' СБОй ' }, acked), [row, rows[2]]);
  assert.deepEqual(select(rows, { ...all, term: '[.*' }, acked), [rows[1]]);
  assert.deepEqual(select(rows, { term: ' A ', level: 1, open: true }, acked), [rows[1]]);
});
