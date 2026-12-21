"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Incidents = require("./model.js");

test("exposes the same API through CommonJS and globalThis", function () {
  assert.strictEqual(globalThis.Incidents, Incidents);
  assert.deepEqual(Object.keys(Incidents).sort(), ["parse", "select"]);
});

test("parse ignores empty lines and supports LF and CRLF", function () {
  assert.deepEqual(Incidents.parse(" \n\t\r\n\n"), { rows: [], invalid: 0 });

  const result = Incidents.parse(
    '{"id":"a","rev":1,"ts":0,"level":1,"title":" One "}\r\n' +
      '\r\n{"id":"b","rev":1,"ts":2147483647,"level":3,"title":"Two"}\n'
  );
  assert.deepEqual(result, {
    rows: [
      { id: "a", rev: 1, ts: 0, level: 1, title: "One" },
      { id: "b", rev: 1, ts: 2147483647, level: 3, title: "Two" }
    ],
    invalid: 0
  });
});

test("parse trims titles, drops extra fields, and sorts by level, timestamp, and id", function () {
  const result = Incidents.parse(
    [
      '{"id":"b","rev":1,"ts":20,"level":2,"title":" Beta ","extra":true}',
      '{"id":"a","rev":1,"ts":20,"level":1,"title":"lower"}',
      '{"id":"A","rev":1,"ts":20,"level":1,"title":"upper"}',
      '{"id":"z","rev":1,"ts":30,"level":1,"title":"newer"}',
      '{"id":"c","rev":1,"ts":10,"level":2,"title":"older"}'
    ].join("\n")
  );

  assert.deepEqual(result.rows, [
    { id: "z", rev: 1, ts: 30, level: 1, title: "newer" },
    { id: "A", rev: 1, ts: 20, level: 1, title: "upper" },
    { id: "a", rev: 1, ts: 20, level: 1, title: "lower" },
    { id: "b", rev: 1, ts: 20, level: 2, title: "Beta" },
    { id: "c", rev: 1, ts: 10, level: 2, title: "older" }
  ]);
  assert.equal(result.invalid, 0);
  assert.deepEqual(Object.keys(result.rows[0]), ["id", "rev", "ts", "level", "title"]);
});

test("parse counts every malformed line and invalid event", function () {
  const longId = "a".repeat(65);
  const lines = [
    "{",
    "null",
    "[]",
    "42",
    '"text"',
    "{}",
    '{"id":"","rev":1,"deleted":true}',
    '{"id":"has space","rev":1,"deleted":true}',
    JSON.stringify({ id: longId, rev: 1, deleted: true }),
    '{"id":1,"rev":1,"deleted":true}',
    '{"id":"a","rev":0,"deleted":true}',
    '{"id":"a","rev":1.5,"deleted":true}',
    '{"id":"a","rev":2147483648,"deleted":true}',
    '{"id":"a","rev":"1","deleted":true}',
    '{"id":"a","rev":1,"ts":0,"level":1,"title":"x","deleted":null}',
    '{"id":"a","rev":1,"ts":0,"level":1,"title":"x","deleted":1}',
    '{"id":"a","rev":1,"level":1,"title":"x"}',
    '{"id":"a","rev":1,"ts":-1,"level":1,"title":"x"}',
    '{"id":"a","rev":1,"ts":1.5,"level":1,"title":"x"}',
    '{"id":"a","rev":1,"ts":2147483648,"level":1,"title":"x"}',
    '{"id":"a","rev":1,"ts":"0","level":1,"title":"x"}',
    '{"id":"a","rev":1,"ts":0,"title":"x"}',
    '{"id":"a","rev":1,"ts":0,"level":0,"title":"x"}',
    '{"id":"a","rev":1,"ts":0,"level":4,"title":"x"}',
    '{"id":"a","rev":1,"ts":0,"level":1.5,"title":"x"}',
    '{"id":"a","rev":1,"ts":0,"level":"1","title":"x"}',
    '{"id":"a","rev":1,"ts":0,"level":1}',
    '{"id":"a","rev":1,"ts":0,"level":1,"title":""}',
    '{"id":"a","rev":1,"ts":0,"level":1,"title":"  \\t "}',
    '{"id":"a","rev":1,"ts":0,"level":1,"title":1}'
  ];

  assert.deepEqual(Incidents.parse(lines.join("\n")), {
    rows: [],
    invalid: lines.length
  });
});

test("parse resolves revisions using valid events only and drops winning tombstones", function () {
  const result = Incidents.parse(
    [
      '{"id":"a","rev":1,"ts":1,"level":1,"title":"old"}',
      '{"id":"a","rev":3,"ts":3,"level":1,"title":"new"}',
      '{"id":"a","rev":2,"ts":2,"level":1,"title":"ignored"}',
      '{"id":"a","rev":3,"deleted":true}',
      '{"id":"b","rev":2,"ts":2,"level":2,"title":"first"}',
      '{"id":"b","rev":2,"ts":4,"level":2,"title":"last"}',
      '{"id":"b","rev":1,"ts":1,"level":2,"title":"ignored"}',
      '{"id":"c","rev":2,"deleted":true,"ts":"ignored","title":null}',
      '{"id":"c","rev":1,"ts":1,"level":1,"title":"ignored"}',
      '{"id":"c","rev":2,"ts":5,"level":1,"title":"resurrected"}',
      '{"id":"d","rev":1,"deleted":true}',
      '{"id":"d","rev":2,"ts":6,"level":3,"title":"live"}'
    ].join("\n")
  );

  assert.deepEqual(result, {
    rows: [
      { id: "c", rev: 2, ts: 5, level: 1, title: "resurrected" },
      { id: "b", rev: 2, ts: 4, level: 2, title: "last" },
      { id: "d", rev: 2, ts: 6, level: 3, title: "live" }
    ],
    invalid: 0
  });
});

test("an invalid later event cannot displace a valid winner", function () {
  const result = Incidents.parse(
    '{"id":"a","rev":2,"ts":2,"level":1,"title":"valid"}\n' +
      '{"id":"a","rev":3,"ts":3,"level":9,"title":"invalid"}\n' +
      '{"id":"a","rev":3,"deleted":"true"}'
  );
  assert.deepEqual(result.rows, [
    { id: "a", rev: 2, ts: 2, level: 1, title: "valid" }
  ]);
  assert.equal(result.invalid, 2);
});

test("select combines term, level, and open filters without changing order", function () {
  const rows = [
    { id: "a1", rev: 1, ts: 10, level: 1, title: "Critical Failure" },
    { id: "b2", rev: 1, ts: 20, level: 2, title: "Recovered" },
    { id: "C3", rev: 1, ts: 30, level: 1, title: "Other" },
    { id: "d4", rev: 1, ts: 40, level: 3, title: "Disk FULL" }
  ];
  const original = structuredClone(rows);

  assert.deepEqual(
    Incidents.select(rows, { term: "  failure ", level: 0, open: false }, []),
    [rows[0]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "B2", level: 0, open: false }, []),
    [rows[1]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "full", level: 3, open: false }, []),
    [rows[3]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 1, open: true }, ["a1"]),
    [rows[2]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 0, open: true }, ["a1", "c3"]),
    [rows[1], rows[2], rows[3]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "critical", level: 2, open: false }, []),
    []
  );
  assert.deepEqual(rows, original);
});

test("select always returns a new array and leaves acknowledgments untouched", function () {
  const rows = [];
  const acked = [];
  const selected = Incidents.select(rows, { term: "", level: 0, open: false }, acked);
  assert.notStrictEqual(selected, rows);
  assert.deepEqual(selected, []);
  assert.deepEqual(acked, []);
});
