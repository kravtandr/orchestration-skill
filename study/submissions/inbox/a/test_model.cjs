const test = require('node:test');
const assert = require('node:assert/strict');
const api = require('./model.js');
const { parse, select } = api;
const row = { id: 'A', rev: 1, ts: 0, level: 3, title: 'Сбой [.*]' };
const lines = (...events) => events.map(e => JSON.stringify(e)).join('\r\n');

test('same global and CommonJS API, blank lines, malformed input and normalization', () => {
  assert.equal(api, globalThis.Incidents);
  assert.deepEqual(parse(' \n\t\r\n'), { rows: [], invalid: 0 });
  assert.deepEqual(parse('bad\n \r\n' + lines(null, [], 1, false, 's', {},
    { ...row, deleted: false, extra: 2, title: '  Сбой [.*]\t' })), { rows: [row], invalid: 7 });
});

test('strict types, ranges and inclusive endpoints', () => {
  const max = 2147483647;
  const valid = { ...row, id: 'a_9-'.repeat(16), rev: max, ts: max };
  const bad = Object.entries({
    id: [1, '', 'a b', '$', 'я', 'a'.repeat(65), 'x\n'],
    rev: [0, 1.1, '1', max + 1, true], ts: [-1, 0.5, max + 1, '0', null],
    level: [0, 4, '1', 2.5], title: [null, {}, ' \t', 1], deleted: [null, 0, 'true']
  }).flatMap(([key, values]) => values.map(value => ({ ...row, [key]: value })));
  assert.deepEqual(parse(lines(valid, ...bad)), { rows: [valid], invalid: bad.length });
});

test('highest valid numeric revision, last valid tie including deletes', () => {
  const live = { ...row, rev: 10 };
  const del = { id: 'A', rev: 10, deleted: true, level: 'bad' };
  assert.deepEqual(parse(lines(live, del, { ...row, rev: 9 })), { rows: [], invalid: 0 });
  assert.deepEqual(parse(lines(del, live, live, { ...row, rev: 11, title: '' }, row)),
    { rows: [live], invalid: 1 });
});

test('level, descending time and code unit order, safe special ids', () => {
  const events = ['a', '__proto__', 'Z', 'constructor', 'A'].map(id => ({ ...row, id }));
  const { rows } = parse(lines(...events, { ...row, id: 'new', ts: 5 },
    { ...row, id: 'urgent', level: 1 }));
  assert.deepEqual(rows.map(r => r.id), ['urgent', 'new', 'A', 'Z', '__proto__', 'a', 'constructor']);
});

test('literal case-insensitive AND filters, exact ack, immutable inputs', () => {
  const rows = Object.freeze([Object.freeze(row), Object.freeze({ ...row, id: 'a', level: 2 })]);
  const ack = Object.freeze(['A']);
  const filter = Object.freeze({ term: ' ', level: 0, open: false });
  const all = select(rows, filter, ack);
  assert.notEqual(all, rows);
  assert.deepEqual(all, rows);
  assert.deepEqual(select(rows, { term: ' сбОЙ [.*] ', level: 2, open: true }, ack), [rows[1]]);
  assert.deepEqual(select(rows, { term: 'A', level: 0, open: true }, ack), [rows[1]]);
  assert.deepEqual(select(rows, { term: 'A', level: 3, open: true }, ack), []);
  assert.deepEqual(select(rows, { ...filter, term: '^.*$' }, ack), []);
});
