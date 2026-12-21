(function (root, factory) {
  "use strict";

  var api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  root.Incidents = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var ID_PATTERN = /^[a-zA-Z0-9_-]{1,64}$/;
  var MAX_INTEGER = 2147483647;

  function isObject(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
  }

  function isValidInteger(value) {
    return Number.isInteger(value) && value >= 0 && value <= MAX_INTEGER;
  }

  function parse(text) {
    var winners = new Map();
    var invalid = 0;
    var lines = text.split(/\r?\n/);

    for (var index = 0; index < lines.length; index += 1) {
      var line = lines[index];
      if (line.trim() === "") {
        continue;
      }

      var event;
      try {
        event = JSON.parse(line);
      } catch (error) {
        invalid += 1;
        continue;
      }

      if (
        !isObject(event) ||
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
        var deleted = winners.get(event.id);
        if (!deleted || event.rev >= deleted.rev) {
          winners.set(event.id, { rev: event.rev, row: null });
        }
        continue;
      }

      if (
        (event.deleted !== undefined && event.deleted !== false) ||
        !isValidInteger(event.ts) ||
        !Number.isInteger(event.level) ||
        event.level < 1 ||
        event.level > 3 ||
        typeof event.title !== "string" ||
        event.title.trim() === ""
      ) {
        invalid += 1;
        continue;
      }

      var current = winners.get(event.id);
      if (!current || event.rev >= current.rev) {
        winners.set(event.id, {
          rev: event.rev,
          row: {
            id: event.id,
            rev: event.rev,
            ts: event.ts,
            level: event.level,
            title: event.title.trim()
          }
        });
      }
    }

    var rows = [];
    winners.forEach(function (winner) {
      if (winner.row !== null) {
        rows.push(winner.row);
      }
    });

    rows.sort(function (left, right) {
      if (left.level !== right.level) {
        return left.level - right.level;
      }
      if (left.ts !== right.ts) {
        return right.ts - left.ts;
      }
      if (left.id < right.id) {
        return -1;
      }
      if (left.id > right.id) {
        return 1;
      }
      return 0;
    });

    return { rows: rows, invalid: invalid };
  }

  function select(rows, filters, acked) {
    var term = filters.term.trim().toLowerCase();
    var acknowledged = new Set(acked);

    return rows.filter(function (row) {
      if (filters.level !== 0 && row.level !== filters.level) {
        return false;
      }
      if (filters.open && acknowledged.has(row.id)) {
        return false;
      }
      if (
        term !== "" &&
        !row.title.toLowerCase().includes(term) &&
        !row.id.toLowerCase().includes(term)
      ) {
        return false;
      }
      return true;
    });
  }

  return { parse: parse, select: select };
});
