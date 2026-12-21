(() => {
  'use strict';
  const within = (n, min, max = 2147483647) =>
    Number.isInteger(n) && n >= min && n <= max;

  function normalize(event) {
    if (!event || typeof event !== 'object' || Array.isArray(event)) return null;
    const { id, rev, ts, level, title, deleted } = event;
    if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(id) ||
        !within(rev, 1)) return null;
    if (deleted === true) return { id, rev, deleted };
    if ((deleted !== undefined && deleted !== false) || !within(ts, 0) ||
        !within(level, 1, 3) || typeof title !== 'string' || !title.trim()) return null;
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
      const prior = latest.get(event.id);
      if (!prior || event.rev >= prior.rev) latest.set(event.id, event);
    }
    const rows = [...latest.values()].filter(row => !row.deleted);
    rows.sort((a, b) => a.level - b.level || b.ts - a.ts ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    return { rows, invalid };
  }

  function select(rows, { term, level, open }, acked) {
    const query = term.trim().toLowerCase();
    const seen = new Set(acked);
    return rows.filter(row =>
      (!open || !seen.has(row.id)) && (level === 0 || row.level === level) &&
      (row.title.toLowerCase().includes(query) || row.id.toLowerCase().includes(query)));
  }

  const api = { parse, select };
  globalThis.Incidents = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
