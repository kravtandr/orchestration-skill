"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Incidents = require("./model.js");

function event(overrides) {
  return Object.assign(
    { id: "incident-1", rev: 1, ts: 100, level: 2, title: "Failure" },
    overrides
  );
}

function lines(events) {
  return events.map((item) => JSON.stringify(item)).join("\n");
}

test("exposes the browser global and the Node module API", () => {
  assert.equal(globalThis.Incidents, Incidents);
  assert.deepEqual(Object.keys(Incidents).sort(), ["parse", "select"]);
});

test("parses LF and CRLF, ignores blank lines, trims titles, and drops extra fields", () => {
  const input = [
    "  ",
    JSON.stringify(event({ title: "  Database unavailable  ", extra: "discard" })),
    "",
    JSON.stringify(event({ id: "incident-2", deleted: false })),
    "\t"
  ].join("\r\n");

  assert.deepEqual(Incidents.parse(input), {
    rows: [
      { id: "incident-1", rev: 1, ts: 100, level: 2, title: "Database unavailable" },
      { id: "incident-2", rev: 1, ts: 100, level: 2, title: "Failure" }
    ],
    invalid: 0
  });
});

test("counts every malformed nonblank line and invalid JSON value", () => {
  const input = [
    "{",
    "null",
    "[]",
    '"text"',
    "42",
    "true",
    "{}",
    ""
  ].join("\n");

  assert.deepEqual(Incidents.parse(input), { rows: [], invalid: 7 });
});

test("strictly validates ids and revisions", () => {
  const invalidEvents = [
    event({ id: "" }),
    event({ id: "a".repeat(65) }),
    event({ id: "has space" }),
    event({ id: "точка" }),
    event({ id: 123 }),
    event({ rev: 0 }),
    event({ rev: -1 }),
    event({ rev: 2147483648 }),
    event({ rev: 1.5 }),
    event({ rev: "1" }),
    event({ rev: null })
  ];
  const valid = event({ id: "Az09_-", rev: 2147483647 });

  const result = Incidents.parse(lines([...invalidEvents, valid]));
  assert.equal(result.invalid, invalidEvents.length);
  assert.deepEqual(result.rows, [
    { id: "Az09_-", rev: 2147483647, ts: 100, level: 2, title: "Failure" }
  ]);
});

test("strictly validates live event fields", () => {
  const invalidEvents = [
    event({ deleted: null }),
    event({ deleted: 0 }),
    event({ deleted: "false" }),
    event({ ts: -1 }),
    event({ ts: 2147483648 }),
    event({ ts: 1.5 }),
    event({ ts: "100" }),
    event({ level: 0 }),
    event({ level: 4 }),
    event({ level: 1.5 }),
    event({ level: "2" }),
    event({ title: "" }),
    event({ title: " \t\n " }),
    event({ title: 42 }),
    event({ title: null })
  ];
  delete invalidEvents[0].ts;

  const result = Incidents.parse(lines(invalidEvents));
  assert.deepEqual(result, { rows: [], invalid: invalidEvents.length });
});

test("accepts tombstones without live fields and rejects invalid tombstone envelopes", () => {
  const input = lines([
    { id: "deleted", rev: 1, deleted: true },
    { id: "missing-rev", deleted: true },
    { id: "bad id", rev: 1, deleted: true },
    { id: "bad-rev", rev: true, deleted: true }
  ]);

  assert.deepEqual(Incidents.parse(input), { rows: [], invalid: 3 });
});

test("resolves highest revisions and lets the last valid equal-revision line win", () => {
  const input = lines([
    event({ id: "a", rev: 1, title: "old" }),
    event({ id: "a", rev: 3, ts: 300, title: "first newest" }),
    event({ id: "a", rev: 2, title: "older again" }),
    event({ id: "a", rev: 3, ts: 301, level: 1, title: "last newest" }),
    event({ id: "a", rev: 3, title: "repeated last" })
  ]);

  assert.deepEqual(Incidents.parse(input), {
    rows: [{ id: "a", rev: 3, ts: 100, level: 2, title: "repeated last" }],
    invalid: 0
  });
});

test("ignores invalid lines during revision resolution without adding later invalid counts", () => {
  const input = lines([
    event({ id: "a", rev: 5, title: "kept" }),
    event({ id: "a", rev: 6, title: "invalid", level: 9 }),
    event({ id: "a", rev: 5, title: "equal valid" }),
    event({ id: "a", rev: 4, title: "old valid" }),
    "not json"
  ]);

  const result = Incidents.parse(input);
  assert.equal(result.invalid, 2);
  assert.equal(result.rows[0].title, "equal valid");
  assert.equal(result.rows[0].rev, 5);
});

test("winning tombstones remove rows while older tombstones and live events do not", () => {
  const input = lines([
    event({ id: "gone", rev: 1 }),
    { id: "gone", rev: 2, deleted: true },
    event({ id: "gone", rev: 1, title: "old" }),
    { id: "survives", rev: 1, deleted: true },
    event({ id: "survives", rev: 2, title: "live" }),
    { id: "returns", rev: 3, deleted: true },
    event({ id: "returns", rev: 3, title: "equal rev resurrection" })
  ]);

  const result = Incidents.parse(input);
  assert.equal(result.invalid, 0);
  assert.deepEqual(result.rows.map((row) => row.id), ["returns", "survives"]);
});

test("sorts by level, descending timestamp, then id in code unit order", () => {
  const input = lines([
    event({ id: "b", ts: 50, level: 2 }),
    event({ id: "a", ts: 50, level: 2 }),
    event({ id: "Z", ts: 50, level: 2 }),
    event({ id: "new", ts: 100, level: 2 }),
    event({ id: "urgent", ts: 0, level: 1 }),
    event({ id: "later", ts: 2147483647, level: 3 })
  ]);

  assert.deepEqual(
    Incidents.parse(input).rows.map((row) => row.id),
    ["urgent", "new", "Z", "a", "b", "later"]
  );
});

test("select combines trimmed case-insensitive search, level, and open filters", () => {
  const rows = [
    { id: "DB-1", rev: 1, ts: 30, level: 1, title: "Disk Full" },
    { id: "API-2", rev: 1, ts: 20, level: 2, title: "Database Slow" },
    { id: "WEB-3", rev: 1, ts: 10, level: 2, title: "Unavailable" }
  ];
  const acked = ["DB-1", "WEB-3"];

  assert.deepEqual(
    Incidents.select(rows, { term: "  database ", level: 0, open: false }, acked).map((row) => row.id),
    ["API-2"]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "db-", level: 1, open: true }, acked),
    []
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "", level: 2, open: true }, acked).map((row) => row.id),
    ["API-2"]
  );
});

test("select matches ids literally and treats an empty term as match all", () => {
  const rows = [
    { id: "A.B", rev: 1, ts: 1, level: 1, title: "One" },
    { id: "AXB", rev: 1, ts: 2, level: 1, title: "Two" }
  ];

  assert.deepEqual(
    Incidents.select(rows, { term: "a.b", level: 0, open: false }, []).map((row) => row.id),
    ["A.B"]
  );
  assert.deepEqual(
    Incidents.select(rows, { term: "   ", level: 0, open: false }, []),
    rows
  );
});

test("select preserves order and never mutates its inputs", () => {
  const rows = [
    { id: "first", rev: 1, ts: 2, level: 1, title: "Alpha" },
    { id: "second", rev: 1, ts: 1, level: 2, title: "Beta" }
  ];
  const filters = { term: "", level: 0, open: false };
  const acked = ["second"];
  const rowsSnapshot = structuredClone(rows);
  const filtersSnapshot = { ...filters };
  const ackedSnapshot = [...acked];

  const selected = Incidents.select(rows, filters, acked);
  assert.notEqual(selected, rows);
  assert.deepEqual(selected, rows);
  assert.deepEqual(rows, rowsSnapshot);
  assert.deepEqual(filters, filtersSnapshot);
  assert.deepEqual(acked, ackedSnapshot);
});

test("empty input and tombstones-only input produce an empty board", () => {
  assert.deepEqual(Incidents.parse(" \n\t\r\n"), { rows: [], invalid: 0 });
  assert.deepEqual(Incidents.parse(lines([{ id: "a", rev: 1, deleted: true }])), {
    rows: [],
    invalid: 0
  });
});
