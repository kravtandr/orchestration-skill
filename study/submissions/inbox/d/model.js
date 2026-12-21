(function (root) {
  'use strict';

  var ID_RE = /^[a-zA-Z0-9_-]{1,64}$/;
  var MAX_INT = 2147483647;

  function isValidId(value) {
    return typeof value === 'string' && ID_RE.test(value);
  }

  function isValidRev(value) {
    return (
      typeof value === 'number' &&
      Number.isInteger(value) &&
      value >= 1 &&
      value <= MAX_INT
    );
  }

  function parseEvent(raw) {
    if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
      return null;
    }

    if (!isValidId(raw.id) || !isValidRev(raw.rev)) {
      return null;
    }

    if (raw.deleted === true) {
      return { id: raw.id, rev: raw.rev, deleted: true };
    }

    if (raw.deleted !== undefined && raw.deleted !== false) {
      return null;
    }

    if (
      typeof raw.ts !== 'number' ||
      !Number.isInteger(raw.ts) ||
      raw.ts < 0 ||
      raw.ts > MAX_INT
    ) {
      return null;
    }

    if (
      typeof raw.level !== 'number' ||
      !Number.isInteger(raw.level) ||
      raw.level < 1 ||
      raw.level > 3
    ) {
      return null;
    }

    if (typeof raw.title !== 'string') {
      return null;
    }

    var title = raw.title.trim();
    if (title.length === 0) {
      return null;
    }

    return {
      id: raw.id,
      rev: raw.rev,
      ts: raw.ts,
      level: raw.level,
      title: title,
    };
  }

  function compareRows(a, b) {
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
  }

  function parse(text) {
    var invalid = 0;
    var winners = Object.create(null);
    var lines = String(text).split(/\r?\n/);

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (line.trim() === '') {
        continue;
      }

      var parsed;
      try {
        parsed = JSON.parse(line);
      } catch (_err) {
        invalid += 1;
        continue;
      }

      var event = parseEvent(parsed);
      if (!event) {
        invalid += 1;
        continue;
      }

      var prev = winners[event.id];
      if (!prev || event.rev > prev.rev || event.rev === prev.rev) {
        winners[event.id] = event;
      }
    }

    var rows = [];
    for (var id in winners) {
      if (!Object.prototype.hasOwnProperty.call(winners, id)) {
        continue;
      }
      var winner = winners[id];
      if (winner.deleted === true) {
        continue;
      }
      rows.push({
        id: winner.id,
        rev: winner.rev,
        ts: winner.ts,
        level: winner.level,
        title: winner.title,
      });
    }

    rows.sort(compareRows);

    return { rows: rows, invalid: invalid };
  }

  function select(rows, options, acked) {
    var source = Array.isArray(rows) ? rows : [];
    var opts = options && typeof options === 'object' ? options : {};
    var term =
      typeof opts.term === 'string' ? opts.term.trim().toLowerCase() : '';
    var level = typeof opts.level === 'number' ? opts.level : 0;
    var openOnly = opts.open === true;
    var ackSet = Object.create(null);

    if (Array.isArray(acked)) {
      for (var i = 0; i < acked.length; i++) {
        var ackId = acked[i];
        if (typeof ackId === 'string') {
          ackSet[ackId] = true;
        }
      }
    }

    var out = [];
    for (var j = 0; j < source.length; j++) {
      var row = source[j];
      if (openOnly && ackSet[row.id]) {
        continue;
      }
      if (level !== 0 && row.level !== level) {
        continue;
      }
      if (term !== '') {
        var idLower = row.id.toLowerCase();
        var titleLower = row.title.toLowerCase();
        if (idLower.indexOf(term) === -1 && titleLower.indexOf(term) === -1) {
          continue;
        }
      }
      out.push(row);
    }

    return out;
  }

  var Incidents = {
    parse: parse,
    select: select,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = Incidents;
  }
  if (typeof root !== 'undefined') {
    root.Incidents = Incidents;
  }
})(typeof globalThis !== 'undefined' ? globalThis : typeof self !== 'undefined' ? self : this);