"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const Incidents = require("./model.js");

function event(overrides) {
  return Object.assign(
    { id: "incident-1", rev: 1, ts: 100, level: 2, title: "Failure" },
    overrides
  );
}

function line(value) {
  return JSON.stringify(value);
}

test("exposes the same API through Node and a classic browser script", () => {
  assert.equal(typeof Incidents.parse, "function");
  assert.equal(typeof Incidents.select, "function");
  assert.equal(globalThis.Incidents, Incidents);

  const context = {};
  vm.runInNewContext(
    fs.readFileSync(require.resolve("./model.js"), "utf8"),
    context
  );
  assert.equal(typeof context.Incidents.parse, "function");
  assert.equal(typeof context.Incidents.select, "function");
  assert.equal(
    JSON.stringify(context.Incidents.parse("")),
    '{"rows":[],"invalid":0}'
  );
});

test("parses LF and CRLF, ignores blank lines, trims titles, and drops extra fields", () => {
  const result = Incidents.parse(
    "\n  \r\n" +
      line(event({ title: "  Database down  ", extra: "discard" })) +
      "\r\n\t\r\n" +
      line(event({ id: "second", rev: 2, ts: 0, level: 1, title: "Ok", deleted: false }))
  );

  assert.deepEqual(result, {
    rows: [
      { id: "second", rev: 2, ts: 0, level: 1, title: "Ok" },
      { id: "incident-1", rev: 1, ts: 100, level: 2, title: "Database down" }
    ],
    invalid: 0
  });
});

test("counts malformed JSON and every invalid non-object event", () => {
  const input = [
    "{",
    "null",
    "[]",
    '"text"',
    "42",
    "true",
    line(event({ id: "valid", title: "Valid" }))
  ].join("\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [{ id: "valid", rev: 1, ts: 100, level: 2, title: "Valid" }],
    invalid: 6
  });
});

test("validates ids and revisions strictly", () => {
  const invalidEvents = [
    event({ id: "" }),
    event({ id: "has space" }),
    event({ id: "slash/not-valid" }),
    event({ id: "a".repeat(65) }),
    event({ id: 123 }),
    event({ rev: 0 }),
    event({ rev: -1 }),
    event({ rev: 1.5 }),
    event({ rev: "1" }),
    event({ rev: 2147483648 }),
    event({ rev: null })
  ];
  const validEvents = [
    event({ id: "a".repeat(64), rev: 1 }),
    event({ id: "AZaz09_-", rev: 2147483647, ts: 2147483647 })
  ];

  const result = Incidents.parse(invalidEvents.concat(validEvents).map(line).join("\n"));
  assert.equal(result.invalid, invalidEvents.length);
  assert.deepEqual(
    result.rows.map((row) => row.id),
    ["AZaz09_-", "a".repeat(64)]
  );
});

test("validates live event fields without coercion", () => {
  const invalidEvents = [
    event({ ts: -1 }),
    event({ ts: 1.5 }),
    event({ ts: "100" }),
    event({ ts: 2147483648 }),
    event({ level: 0 }),
    event({ level: 4 }),
    event({ level: 1.5 }),
    event({ level: "2" }),
    event({ title: "" }),
    event({ title: " \t\n " }),
    event({ title: 42 }),
    event({ deleted: null }),
    event({ deleted: 0 }),
    event({ deleted: "false" })
  ];

  const result = Incidents.parse(invalidEvents.map(line).join("\n"));
  assert.deepEqual(result, { rows: [], invalid: invalidEvents.length });
});

test("accepts boundary values and an absent or false deleted flag", () => {
  const result = Incidents.parse(
    line(event({ ts: 0, level: 1 })) +
      "\n" +
      line(event({ id: "other", ts: 2147483647, level: 3, deleted: false }))
  );
  assert.equal(result.invalid, 0);
  assert.equal(result.rows[0].ts, 0);
  assert.equal(result.rows[1].ts, 2147483647);
});

test("uses highest valid revision and last valid line on equal revisions", () => {
  const input = [
    event({ rev: 2, title: "new" }),
    event({ rev: 1, title: "old" }),
    event({ rev: 2, title: "newest" }),
    event({ rev: 2, title: "   " }),
    event({ rev: 3, ts: "invalid" }),
    event({ rev: 3, title: "last" })
  ];

  const result = Incidents.parse(input.map(line).join("\n"));
  assert.deepEqual(result.rows, [
    { id: "incident-1", rev: 3, ts: 100, level: 2, title: "last" }
  ]);
  assert.equal(result.invalid, 2);
});

test("tombstones need only id and rev and winning tombstones are dropped", () => {
  const input = [
    event({ title: "live" }),
    { id: "incident-1", rev: 2, deleted: true },
    { id: "gone", rev: 1, deleted: true, ts: "anything", title: null },
    { id: "bad", rev: 0, deleted: true }
  ];

  assert.deepEqual(Incidents.parse(input.map(line).join("\n")), {
    rows: [],
    invalid: 1
  });
});

test("equal-revision deletes and later valid revivals follow line order", () => {
  const deleted = Incidents.parse(
    line(event({ rev: 4 })) + "\n" + line({ id: "incident-1", rev: 4, deleted: true })
  );
  assert.deepEqual(deleted, { rows: [], invalid: 0 });

  const revived = Incidents.parse(
    line({ id: "incident-1", rev: 4, deleted: true }) +
      "\n" +
      line(event({ rev: 4, title: "revived" }))
  );
  assert.equal(revived.rows[0].title, "revived");
  assert.equal(revived.invalid, 0);
});

test("older tombstones do not remove newer live rows", () => {
  const result = Incidents.parse(
    line(event({ rev: 5, title: "current" })) +
      "\n" +
      line({ id: "incident-1", rev: 4, deleted: true })
  );
  assert.equal(result.rows[0].title, "current");
  assert.equal(result.invalid, 0);
});

test("sorts by level, descending timestamp, then code-unit id order", () => {
  const rows = [
    event({ id: "b", ts: 10, level: 2 }),
    event({ id: "a", ts: 10, level: 2 }),
    event({ id: "Z", ts: 10, level: 2 }),
    event({ id: "new", ts: 20, level: 2 }),
    event({ id: "first", ts: 0, level: 1 }),
    event({ id: "last", ts: 2147483647, level: 3 })
  ];

  const result = Incidents.parse(rows.map(line).join("\n"));
  assert.deepEqual(
    result.rows.map((row) => row.id),
    ["first", "new", "Z", "a", "b", "last"]
  );
});

test("select combines trimmed literal search, level, and open filters", () => {
  const rows = [
    { id: "DB-1", rev: 1, ts: 10, level: 1, title: "Disk Full" },
    { id: "API-2", rev: 1, ts: 20, level: 2, title: "Database slow" },
    { id: "JOB-3", rev: 1, ts: 30, level: 2, title: "Retrying" }
  ];

  assert.deepEqual(
    Incidents.select(rows, { term: "  DATABASE ", level: 0, open: false }, []),
    [rows[1]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "db-", level: 0, open: false }, []),
    [rows[0]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 2, open: false }, []),
    [rows[1], rows[2]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 0, open: true }, ["DB-1", "JOB-3"]),
    [rows[1]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "disk", level: 1, open: true }, ["DB-1"]),
    []
  );
});

test("select treats search literally and matches empty terms", () => {
  const rows = [
    { id: "A", rev: 1, ts: 1, level: 1, title: "a.b [x]" },
    { id: "B", rev: 1, ts: 2, level: 1, title: "axb" }
  ];
  assert.deepEqual(
    Incidents.select(rows, { term: "A.B", level: 0, open: false }, []),
    [rows[0]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "[X]", level: 0, open: false }, []),
    [rows[0]]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "   ", level: 0, open: false }, []),
    rows
  );
});

test("select preserves order and does not mutate inputs", () => {
  const rows = Object.freeze([
    Object.freeze({ id: "B", rev: 1, ts: 1, level: 2, title: "Second" }),
    Object.freeze({ id: "A", rev: 1, ts: 2, level: 1, title: "First" })
  ]);
  const filters = Object.freeze({ term: "", level: 0, open: false });
  const acked = Object.freeze(["A"]);
  const selected = Incidents.select(rows, filters, acked);

  assert.notEqual(selected, rows);
  assert.deepEqual(selected, rows);
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 0, open: true }, acked),
    [rows[0]]
  );
});
