'use strict';

const { test, describe } = require('node:test');
const assert = require('node:assert/strict');

const Incidents = require('./model.js');

describe('Incidents.parse', () => {
  test('returns empty rows and zero invalid for empty input', () => {
    assert.deepEqual(Incidents.parse(''), { rows: [], invalid: 0 });
    assert.deepEqual(Incidents.parse('  \n \r\n'), { rows: [], invalid: 0 });
  });

  test('parses a valid event and trims title', () => {
    const result = Incidents.parse(
      '{"id":"a1","rev":1,"ts":100,"level":2,"title":"  hello  "}\n'
    );
    assert.equal(result.invalid, 0);
    assert.deepEqual(result.rows, [
      { id: 'a1', rev: 1, ts: 100, level: 2, title: 'hello' },
    ]);
  });

  test('counts malformed JSON lines as invalid', () => {
    const result = Incidents.parse('not json\n{"id":"x","rev":1,"ts":0,"level":1,"title":"t"}\n');
    assert.equal(result.invalid, 1);
    assert.equal(result.rows.length, 1);
  });

  test('rejects invalid events without counting superseded revisions', () => {
    const text = [
      '{"id":"x","rev":1,"ts":0,"level":1,"title":"one"}',
      '{"id":"x","rev":2,"ts":0,"level":4,"title":"bad"}',
      '{"id":"x","rev":3,"ts":0,"level":1,"title":"three"}',
    ].join('\n');
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 1);
    assert.deepEqual(result.rows, [
      { id: 'x', rev: 3, ts: 0, level: 1, title: 'three' },
    ]);
  });

  test('keeps the last valid line on equal revision', () => {
    const text = [
      '{"id":"dup","rev":2,"ts":10,"level":1,"title":"first"}',
      '{"id":"dup","rev":2,"ts":20,"level":2,"title":"second"}',
    ].join('\n');
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 0);
    assert.deepEqual(result.rows, [
      { id: 'dup', rev: 2, ts: 20, level: 2, title: 'second' },
    ]);
  });

  test('drops winning tombstones and keeps live rows sorted', () => {
    const text = [
      '{"id":"gone","rev":1,"ts":1,"level":1,"title":"x"}',
      '{"id":"gone","rev":2,"deleted":true}',
      '{"id":"b","rev":1,"ts":50,"level":2,"title":"b"}',
      '{"id":"a","rev":1,"ts":100,"level":1,"title":"a"}',
    ].join('\n');
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 0);
    assert.deepEqual(result.rows, [
      { id: 'a', rev: 1, ts: 100, level: 1, title: 'a' },
      { id: 'b', rev: 1, ts: 50, level: 2, title: 'b' },
    ]);
  });

  test('tombstone-only snapshot clears live rows', () => {
    const text = '{"id":"x","rev":1,"deleted":true}';
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 0);
    assert.deepEqual(result.rows, []);
  });

  test('does not coerce types', () => {
    const text = [
      '{"id":"x","rev":"1","ts":0,"level":1,"title":"t"}',
      '{"id":"y","rev":1,"ts":0,"level":1,"title":"ok"}',
    ].join('\n');
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 1);
    assert.deepEqual(result.rows, [
      { id: 'y', rev: 1, ts: 0, level: 1, title: 'ok' },
    ]);
  });

  test('rejects deleted values other than true for live events', () => {
    const text = '{"id":"x","rev":1,"ts":0,"level":1,"title":"t","deleted":"false"}';
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 1);
    assert.deepEqual(result.rows, []);
  });

  test('equal-rev tombstone wins over older live line', () => {
    const text = [
      '{"id":"x","rev":2,"ts":0,"level":1,"title":"live"}',
      '{"id":"x","rev":2,"deleted":true}',
    ].join('\n');
    const result = Incidents.parse(text);
    assert.equal(result.invalid, 0);
    assert.deepEqual(result.rows, []);
  });
});

describe('Incidents.select', () => {
  const rows = [
    { id: 'b', rev: 1, ts: 100, level: 1, title: 'Bravo' },
    { id: 'a', rev: 1, ts: 200, level: 2, title: 'Alpha' },
    { id: 'c', rev: 1, ts: 50, level: 3, title: 'Charlie' },
  ];

  test('returns all rows when filters are default', () => {
    const result = Incidents.select(rows, { term: '', level: 0, open: false }, []);
    assert.deepEqual(result, rows);
  });

  test('filters by term in title or id', () => {
    const byTitle = Incidents.select(rows, { term: 'alp', level: 0, open: false }, []);
    assert.deepEqual(byTitle, [rows[1]]);
    const byId = Incidents.select(rows, { term: 'B', level: 0, open: false }, []);
    assert.deepEqual(byId, [rows[0]]);
  });

  test('filters by exact level', () => {
    const result = Incidents.select(rows, { term: '', level: 2, open: false }, []);
    assert.deepEqual(result, [rows[1]]);
  });

  test('open hides acknowledged rows', () => {
    const result = Incidents.select(rows, { term: '', level: 0, open: true }, ['a']);
    assert.deepEqual(result, [rows[0], rows[2]]);
  });

  test('does not mutate inputs', () => {
    const copy = rows.map((row) => ({ ...row }));
    const acked = ['a'];
    const filters = { term: 'a', level: 2, open: true };
    Incidents.select(copy, filters, acked);
    assert.deepEqual(copy, rows);
    assert.deepEqual(filters, { term: 'a', level: 2, open: true });
    assert.deepEqual(acked, ['a']);
  });

  test('applies all predicates together', () => {
    const result = Incidents.select(
      rows,
      { term: 'char', level: 3, open: true },
      ['c']
    );
    assert.deepEqual(result, []);
  });
});