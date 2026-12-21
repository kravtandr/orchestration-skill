const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const api = require('./model.js');
const { parse, select } = api;
const base = { id: 'A', rev: 1, ts: 0, level: 1, title: 'Сбой' };
const lines = events => events.map(value => JSON.stringify(value)).join('\r\n');

test('classic script and CommonJS expose the same API', () => {
  assert.equal(globalThis.Incidents, api);
  const context = {};
  vm.runInNewContext(readFileSync(require.resolve('./model.js'), 'utf8'), context);
  assert.equal(typeof context.Incidents.select, 'function');
  assert.equal(context.Incidents.parse(lines([base])).rows[0].id, 'A');
});

test('blank lines, malformed JSON, trimming, limits and extra keys', () => {
  const row = { ...base, id: '-_0a'.repeat(16), rev: 2147483647, ts: 2147483647, level: 3 };
  assert.deepEqual(parse(' \n\t\r\n{\n' + lines([null, [], 0, 'a', false, {},
    { ...row, title: '  Сбой\t', deleted: false, extra: 1 }])), { rows: [row], invalid: 7 });
  assert.deepEqual(parse(' \n'), { rows: [], invalid: 0 });
});

test('strict validation rejects each bad field independently', () => {
  for (const [key, values] of Object.entries({
    id: ['', 'a.'.repeat(2), 'Я', 'a'.repeat(65), 1, ['a'], null, undefined],
    rev: [0, 1.2, 2147483648, '2', true, undefined],
    ts: [-1, 1.2, 2147483648, '0', null, undefined],
    level: [0, 4, 1.5, '1', true, undefined],
    title: [' \t', '', 1, {}, undefined],
    deleted: [0, 1, 'false', null]
  })) {
    for (const value of values) {
      assert.deepEqual(parse(lines([{ ...base, [key]: value }])), { rows: [], invalid: 1 }, key);
    }
  }
});

test('last valid tie wins including tombstones and stale repeats', () => {
  const live = { ...base, rev: 10 };
  const gone = { id: 'A', rev: 10, deleted: true, level: null };
  const bad = { ...live, rev: 11, title: '' };
  assert.deepEqual(parse(lines([live, live, gone, base, bad])), { rows: [], invalid: 1 });
  assert.deepEqual(parse(lines([gone, live, { ...base, rev: 9 }, bad])), { rows: [live], invalid: 1 });
  assert.deepEqual(parse(lines([live, { ...live, title: 'new' }])).rows[0].title, 'new');
});

test('level, descending time and code unit order with exact ids', () => {
  const input = ['a', '_', 'A', '__proto__', 'constructor', 'Z'].map(id => ({ ...base, id }));
  input.push({ ...base, id: 'first', ts: 2 }, { ...base, id: 'last', level: 2, ts: 3 });
  assert.deepEqual(parse(lines(input)).rows.map(row => row.id),
    ['first', 'A', 'Z', '_', '__proto__', 'a', 'constructor', 'last']);
});

test('literal case-insensitive combined filters preserve inputs and order', () => {
  const rows = Object.freeze([base, { ...base, id: 'a', title: 'Сбой [.*' },
    { ...base, id: 'Ab', level: 2 }].map(Object.freeze));
  const acked = Object.freeze(['A']);
  const all = Object.freeze({ term: '', level: 0, open: false });
  assert.notEqual(select(rows, all, acked), rows);
  assert.deepEqual(select(rows, all, acked), rows);
  assert.deepEqual(select(rows, { term: ' СБОЙ ', level: 1, open: true }, acked), [rows[1]]);
  assert.deepEqual(select(rows, { ...all, term: '[.*' }, acked), [rows[1]]);
  assert.deepEqual(select(rows, { ...all, term: ' AB ' }, acked), [rows[2]]);
});
