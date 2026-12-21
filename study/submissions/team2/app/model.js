(function (root, factory) {
  "use strict";

  const api = factory();
  root.Incidents = api;
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
})(globalThis, function () {
  "use strict";

  const ID_PATTERN = /^[a-zA-Z0-9_-]{1,64}$/;
  const MAX_INTEGER = 2147483647;

  function isIntegerInRange(value, minimum) {
    return Number.isInteger(value) && value >= minimum && value <= MAX_INTEGER;
  }

  function parse(text) {
    const latest = new Map();
    let invalid = 0;

    for (const line of text.split("\n")) {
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
        !isIntegerInRange(event.rev, 1)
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
        !isIntegerInRange(event.ts, 0) ||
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
        rows.push(event);
      }
    }

    rows.sort(function (a, b) {
      if (a.level !== b.level) {
        return a.level - b.level;
      }
      if (a.ts !== b.ts) {
        return b.ts - a.ts;
      }
      if (a.id < b.id) {
        return -1;
      }
      if (a.id > b.id) {
        return 1;
      }
      return 0;
    });

    return { rows: rows, invalid: invalid };
  }

  function select(rows, options, acked) {
    const term = options.term.trim().toLowerCase();
    const acknowledged = new Set(acked);

    return rows.filter(function (row) {
      if (options.level !== 0 && row.level !== options.level) {
        return false;
      }
      if (options.open && acknowledged.has(row.id)) {
        return false;
      }
      if (term === "") {
        return true;
      }
      return (
        row.title.toLowerCase().includes(term) ||
        row.id.toLowerCase().includes(term)
      );
    });
  }

  return { parse: parse, select: select };
});
