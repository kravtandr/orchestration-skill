(function () {
  'use strict';

  const integer = (n, min, max = 2147483647) => Number.isInteger(n) && n >= min && n <= max;

  function normalize(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const { id, rev, deleted, ts, level, title } = value;
    if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(id) || !integer(rev, 1)) return null;
    if (deleted === true) return { id, rev, deleted };
    if (deleted !== undefined && deleted !== false) return null;
    if (!integer(ts, 0) || !integer(level, 1, 3) || typeof title !== 'string' || !title.trim()) return null;
    return { id, rev, ts, level, title: title.trim() };
  }

  function parse(text) {
    const latest = new Map();
    let invalid = 0;
    for (const line of text.split(/\r?\n/)) {
      if (!line.trim()) continue;
      let event;
      try {
        event = normalize(JSON.parse(line));
      } catch {
        invalid++;
        continue;
      }
      if (!event) {
        invalid++;
        continue;
      }
      const previous = latest.get(event.id);
      if (!previous || event.rev >= previous.rev) latest.set(event.id, event);
    }
    const rows = Array.from(latest.values()).filter(row => !row.deleted);
    rows.sort((a, b) => a.level - b.level || b.ts - a.ts ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    return { rows, invalid };
  }

  function select(rows, { term, level, open }, acked) {
    const query = term.trim().toLowerCase();
    const hidden = open ? new Set(acked) : null;
    return rows.filter(row =>
      (!level || row.level === level) &&
      !hidden?.has(row.id) &&
      (row.title.toLowerCase().includes(query) || row.id.toLowerCase().includes(query)));
  }

  const api = { parse, select };
  globalThis.Incidents = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
