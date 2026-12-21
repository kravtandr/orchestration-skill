(function (root) {
  "use strict";

  const idPattern = /^[a-zA-Z0-9_-]{1,64}$/;
  const maxInteger = 2147483647;

  function validId(id) {
    return typeof id === "string" && idPattern.test(id);
  }

  function validRev(rev) {
    return Number.isInteger(rev) && rev >= 1 && rev <= maxInteger;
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
        !validId(event.id) ||
        !validRev(event.rev)
      ) {
        invalid += 1;
        continue;
      }

      let normalized;
      if (event.deleted === true) {
        normalized = { id: event.id, rev: event.rev, deleted: true };
      } else {
        if (event.deleted !== undefined && event.deleted !== false) {
          invalid += 1;
          continue;
        }

        const title = typeof event.title === "string" ? event.title.trim() : "";
        if (
          !Number.isInteger(event.ts) ||
          event.ts < 0 ||
          event.ts > maxInteger ||
          !Number.isInteger(event.level) ||
          event.level < 1 ||
          event.level > 3 ||
          title === ""
        ) {
          invalid += 1;
          continue;
        }

        normalized = {
          id: event.id,
          rev: event.rev,
          ts: event.ts,
          level: event.level,
          title
        };
      }

      const previous = latest.get(event.id);
      if (previous === undefined || event.rev >= previous.rev) {
        latest.set(event.id, normalized);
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

    return { rows, invalid };
  }

  function select(rows, options, acked) {
    const term = options.term.trim().toLowerCase();
    const acknowledged = new Set(acked);

    return rows.filter(function (row) {
      if (options.open === true && acknowledged.has(row.id)) {
        return false;
      }
      if (options.level !== 0 && row.level !== options.level) {
        return false;
      }
      if (term !== "") {
        const title = row.title.toLowerCase();
        const id = row.id.toLowerCase();
        if (!title.includes(term) && !id.includes(term)) {
          return false;
        }
      }
      return true;
    });
  }

  root.Incidents = { parse, select };
  if (typeof module === "object" && module.exports) {
    module.exports = root.Incidents;
  }
})(globalThis);
