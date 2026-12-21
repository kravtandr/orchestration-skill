(() => {
  'use strict';

  const integer = (value, min, max = 2147483647) =>
    Number.isInteger(value) && value >= min && value <= max;

  function normalize(event) {
    if (!event || typeof event !== 'object' || Array.isArray(event)) return null;
    const { id, rev, deleted, ts, level, title } = event;
    if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(id) ||
        !integer(rev, 1)) return null;
    if (deleted === true) return { id, rev, deleted };
    if ((deleted !== undefined && deleted !== false) ||
        !integer(ts, 0) || !integer(level, 1, 3) ||
        typeof title !== 'string' || !title.trim()) return null;
    return { id, rev, ts, level, title: title.trim() };
  }

  function parse(text) {
    const winners = new Map();
    let invalid = 0;
    for (const line of text.split('\n')) {
      if (!line.trim()) continue;
      let event;
      try {
        event = normalize(JSON.parse(line));
      } catch {
        event = null;
      }
      if (!event) {
        invalid++;
        continue;
      }
      const prior = winners.get(event.id);
      if (!prior || event.rev >= prior.rev) winners.set(event.id, event);
    }
    const rows = Array.from(winners.values()).filter(row => !row.deleted);
    rows.sort((a, b) => a.level - b.level || b.ts - a.ts ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    return { rows, invalid };
  }

  function select(rows, { term, level, open }, acked) {
    const needle = term.trim().toLowerCase();
    const seen = new Set(acked);
    return rows.filter(row =>
      (!open || !seen.has(row.id)) &&
      (level === 0 || level === row.level) &&
      (row.title.toLowerCase().includes(needle) || row.id.toLowerCase().includes(needle)));
  }

  globalThis.Incidents = { parse, select };
  if (typeof module !== 'undefined') module.exports = globalThis.Incidents;
})();
