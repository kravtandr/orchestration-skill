"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Incidents = require("./model.js");

function event(id, rev, ts, level, title, extra = {}) {
  return JSON.stringify({ id, rev, ts, level, title, ...extra });
}

test("exposes the same API through CommonJS and globalThis", function () {
  assert.strictEqual(globalThis.Incidents, Incidents);
  assert.deepEqual(Object.keys(Incidents).sort(), ["parse", "select"]);
});

test("parses LF and CRLF, ignores blank lines, trims titles, and drops extra fields", function () {
  const input = [
    "",
    "   ",
    event("first", 1, 10, 2, "  Hello  ", { ignored: "value" }),
    "\t",
    event("second", 2, 20, 1, "World", { deleted: false, other: 42 }),
    "  "
  ].join("\r\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [
      { id: "second", rev: 2, ts: 20, level: 1, title: "World" },
      { id: "first", rev: 1, ts: 10, level: 2, title: "Hello" }
    ],
    invalid: 0
  });
});

test("counts malformed JSON and invalid event shapes", function () {
  const lines = [
    "{",
    "null",
    "[]",
    "42",
    '"text"',
    "true",
    event("ok", 1, 0, 1, "valid"),
    JSON.stringify({ rev: 1, ts: 0, level: 1, title: "missing id" }),
    JSON.stringify({ id: "", rev: 1, ts: 0, level: 1, title: "empty id" }),
    JSON.stringify({ id: "bad id", rev: 1, ts: 0, level: 1, title: "bad id" }),
    JSON.stringify({ id: "a".repeat(65), rev: 1, ts: 0, level: 1, title: "long id" }),
    JSON.stringify({ id: 7, rev: 1, ts: 0, level: 1, title: "numeric id" }),
    event("rev-zero", 0, 0, 1, "bad"),
    event("rev-negative", -1, 0, 1, "bad"),
    event("rev-large", 2147483648, 0, 1, "bad"),
    event("rev-float", 1.5, 0, 1, "bad"),
    JSON.stringify({ id: "rev-string", rev: "1", ts: 0, level: 1, title: "bad" }),
    event("ts-negative", 1, -1, 1, "bad"),
    event("ts-large", 1, 2147483648, 1, "bad"),
    event("ts-float", 1, 1.5, 1, "bad"),
    JSON.stringify({ id: "ts-string", rev: 1, ts: "0", level: 1, title: "bad" }),
    event("level-zero", 1, 0, 0, "bad"),
    event("level-large", 1, 0, 4, "bad"),
    event("level-float", 1, 0, 1.5, "bad"),
    JSON.stringify({ id: "level-string", rev: 1, ts: 0, level: "1", title: "bad" }),
    JSON.stringify({ id: "title-empty", rev: 1, ts: 0, level: 1, title: " \t\n " }),
    JSON.stringify({ id: "title-number", rev: 1, ts: 0, level: 1, title: 3 }),
    JSON.stringify({ id: "title-missing", rev: 1, ts: 0, level: 1 }),
    JSON.stringify({ id: "deleted-null", rev: 1, ts: 0, level: 1, title: "bad", deleted: null }),
    JSON.stringify({ id: "deleted-zero", rev: 1, ts: 0, level: 1, title: "bad", deleted: 0 }),
    JSON.stringify({ id: "deleted-string", rev: 1, ts: 0, level: 1, title: "bad", deleted: "false" })
  ];

  const result = Incidents.parse(lines.join("\n"));
  assert.deepEqual(result.rows, [
    { id: "ok", rev: 1, ts: 0, level: 1, title: "valid" }
  ]);
  assert.equal(result.invalid, lines.length - 1);
});

test("accepts minimal tombstones and boundary values", function () {
  const input = [
    JSON.stringify({ id: "gone", rev: 2147483647, deleted: true }),
    event("live", 2147483647, 2147483647, 3, "boundary")
  ].join("\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [
      { id: "live", rev: 2147483647, ts: 2147483647, level: 3, title: "boundary" }
    ],
    invalid: 0
  });
});

test("resolves highest revisions and uses the last valid line on ties", function () {
  const input = [
    event("alpha", 1, 10, 1, "old"),
    event("alpha", 3, 30, 2, "new"),
    event("alpha", 2, 20, 3, "older later line"),
    event("beta", 1, 10, 1, "first"),
    event("beta", 1, 11, 2, "last wins"),
    event("gamma", 2, 20, 1, "before delete"),
    JSON.stringify({ id: "gamma", rev: 2, deleted: true }),
    event("delta", 4, 40, 1, "after delete"),
    JSON.stringify({ id: "delta", rev: 3, deleted: true }),
    JSON.stringify({ id: "epsilon", rev: 1, deleted: true }),
    event("epsilon", 1, 50, 1, "restored on equal revision")
  ].join("\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [
      { id: "epsilon", rev: 1, ts: 50, level: 1, title: "restored on equal revision" },
      { id: "delta", rev: 4, ts: 40, level: 1, title: "after delete" },
      { id: "alpha", rev: 3, ts: 30, level: 2, title: "new" },
      { id: "beta", rev: 1, ts: 11, level: 2, title: "last wins" }
    ],
    invalid: 0
  });
});

test("invalid lines never replace a valid event or affect revision resolution", function () {
  const input = [
    event("same", 5, 50, 1, "kept"),
    event("same", 99, 0, 9, "invalid"),
    JSON.stringify({ id: "same", rev: 99, deleted: "yes" }),
    "{bad json}",
    event("same", 5, 50, 1, "kept")
  ].join("\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [{ id: "same", rev: 5, ts: 50, level: 1, title: "kept" }],
    invalid: 3
  });
});

test("sorts by level, descending timestamp, then id by code units", function () {
  const input = [
    event("b", 1, 10, 2, "b"),
    event("a", 1, 20, 1, "a"),
    event("Z", 1, 20, 1, "Z"),
    event("_", 1, 20, 1, "_"),
    event("0", 1, 30, 1, "newer"),
    event("c", 1, 100, 3, "c")
  ].join("\n");

  assert.deepEqual(Incidents.parse(input).rows.map(function (row) {
    return [row.id, row.level, row.ts];
  }), [
    ["0", 1, 30],
    ["Z", 1, 20],
    ["_", 1, 20],
    ["a", 1, 20],
    ["b", 2, 10],
    ["c", 3, 100]
  ]);
});

test("empty and tombstones-only input produce an empty board", function () {
  assert.deepEqual(Incidents.parse(""), { rows: [], invalid: 0 });
  assert.deepEqual(Incidents.parse(" \r\n\t\n"), { rows: [], invalid: 0 });
  assert.deepEqual(Incidents.parse(JSON.stringify({ id: "gone", rev: 1, deleted: true })), {
    rows: [],
    invalid: 0
  });
});

test("select combines trimmed case-insensitive search, level, and open filters", function () {
  const rows = [
    { id: "Alpha-1", rev: 1, ts: 30, level: 1, title: "Disk FULL" },
    { id: "Beta_2", rev: 2, ts: 20, level: 2, title: "Network down" },
    { id: "Gamma3", rev: 3, ts: 10, level: 2, title: "Disk warning" }
  ];
  const acked = ["Alpha-1", "Beta_2"];

  assert.deepEqual(Incidents.select(rows, { term: "  disk ", level: 0, open: false }, acked), [
    rows[0],
    rows[2]
  ]);
  assert.deepEqual(Incidents.select(rows, { term: "ALPHA", level: 0, open: false }, []), [rows[0]]);
  assert.deepEqual(Incidents.select(rows, { term: "", level: 2, open: true }, acked), [rows[2]]);
  assert.deepEqual(Incidents.select(rows, { term: "disk", level: 2, open: true }, acked), [rows[2]]);
  assert.deepEqual(Incidents.select(rows, { term: "", level: 0, open: true }, acked), [rows[2]]);
  assert.deepEqual(Incidents.select(rows, { term: "missing", level: 0, open: false }, acked), []);
});

test("select returns a new array and never mutates its inputs", function () {
  const rows = Object.freeze([
    Object.freeze({ id: "One", rev: 1, ts: 10, level: 1, title: "First" }),
    Object.freeze({ id: "Two", rev: 1, ts: 20, level: 2, title: "Second" })
  ]);
  const options = Object.freeze({ term: " ", level: 0, open: false });
  const acked = Object.freeze(["One"]);

  const selected = Incidents.select(rows, options, acked);
  assert.notStrictEqual(selected, rows);
  assert.deepEqual(selected, rows);
  assert.deepEqual(rows, [
    { id: "One", rev: 1, ts: 10, level: 1, title: "First" },
    { id: "Two", rev: 1, ts: 20, level: 2, title: "Second" }
  ]);
  assert.deepEqual(options, { term: " ", level: 0, open: false });
  assert.deepEqual(acked, ["One"]);
});

test("select matches literal substrings and exact acknowledgment ids", function () {
  const rows = [
    { id: "Node-1", rev: 1, ts: 10, level: 1, title: "a.b [x]" },
    { id: "Node-10", rev: 1, ts: 20, level: 1, title: "Other" }
  ];

  assert.deepEqual(Incidents.select(rows, { term: ".B [", level: 0, open: false }, []), [rows[0]]);
  assert.deepEqual(Incidents.select(rows, { term: "", level: 0, open: true }, ["Node-1"]), [rows[1]]);
  assert.deepEqual(Incidents.select(rows, { term: "", level: 0, open: true }, ["node-1"]), rows);
  assert.deepEqual(Incidents.select(rows, { term: "", level: 0, open: true }, ["Node"]), rows);
});
