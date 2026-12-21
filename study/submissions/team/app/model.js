(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.Incidents = api;
})(typeof globalThis === "object" ? globalThis : this, function () {
  "use strict";

  const ID_PATTERN = /^[a-zA-Z0-9_-]{1,64}$/;
  const MAX_INTEGER = 2147483647;

  function validInteger(value) {
    return Number.isInteger(value) && value >= 0 && value <= MAX_INTEGER;
  }

  function parse(text) {
    const latest = new Map();
    let invalid = 0;

    for (const line of text.split(/\r?\n/)) {
      if (line.trim() === "") {
        continue;
      }

      let event;
      try {
        event = JSON.parse(line);
      } catch {
        invalid += 1;
        continue;
      }

      if (
        event === null ||
        typeof event !== "object" ||
        Array.isArray(event) ||
        typeof event.id !== "string" ||
        !ID_PATTERN.test(event.id) ||
        !Number.isInteger(event.rev) ||
        event.rev < 1 ||
        event.rev > MAX_INTEGER
      ) {
        invalid += 1;
        continue;
      }

      if (event.deleted === true) {
        const previous = latest.get(event.id);
        if (!previous || event.rev >= previous.rev) {
          latest.set(event.id, { id: event.id, rev: event.rev, deleted: true });
        }
        continue;
      }

      if (
        (event.deleted !== undefined && event.deleted !== false) ||
        !validInteger(event.ts) ||
        !Number.isInteger(event.level) ||
        event.level < 1 ||
        event.level > 3 ||
        typeof event.title !== "string" ||
        event.title.trim() === ""
      ) {
        invalid += 1;
        continue;
      }

      const previous = latest.get(event.id);
      if (!previous || event.rev >= previous.rev) {
        latest.set(event.id, {
          id: event.id,
          rev: event.rev,
          ts: event.ts,
          level: event.level,
          title: event.title.trim()
        });
      }
    }

    const rows = [];
    for (const event of latest.values()) {
      if (event.deleted !== true) {
        rows.push({
          id: event.id,
          rev: event.rev,
          ts: event.ts,
          level: event.level,
          title: event.title
        });
      }
    }

    rows.sort(function (a, b) {
      if (a.level !== b.level) {
        return a.level - b.level;
      }
      if (a.ts !== b.ts) {
        return b.ts - a.ts;
      }
      return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    });

    return { rows: rows, invalid: invalid };
  }

  function select(rows, filters, acked) {
    const term = filters.term.trim().toLowerCase();
    const acknowledged = new Set(acked);

    return rows.filter(function (row) {
      if (filters.level !== 0 && row.level !== filters.level) {
        return false;
      }
      if (filters.open === true && acknowledged.has(row.id)) {
        return false;
      }
      return (
        term === "" ||
        row.title.toLowerCase().includes(term) ||
        row.id.toLowerCase().includes(term)
      );
    });
  }

  return { parse: parse, select: select };
});
