/*
 * model.js — ядро диспетчера инцидентов.
 *
 * Чистые синхронные функции без побочных эффектов. Работает и как классический
 * browser-скрипт (globalThis.Incidents), и как CommonJS-модуль (module.exports).
 * Никаких внешних зависимостей, сети и сборки.
 */
'use strict';

(function (global) {
  // Идентификатор: [a-zA-Z0-9_-], длина 1..64.
  var ID_RE = /^[a-zA-Z0-9_-]{1,64}$/;
  var INT32_MAX = 2147483647;

  function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function isIntInRange(value, min, max) {
    return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max;
  }

  /*
   * Валидирует одно разобранное значение как событие.
   * Возвращает чистый объект события (только разрешённые поля, title обрезан)
   * либо null, если значение не является валидным событием.
   *
   * Валидное событие — объект с:
   *   id    — строка по ID_RE;
   *   rev   — целое 1..2147483647;
   * если deleted === true — это «надгробие» (tombstone), больше ничего не нужно;
   * иначе deleted должен отсутствовать или быть false, и событие обязано иметь:
   *   ts    — целое 0..2147483647 (unix-секунды);
   *   level — целое 1..3;
   *   title — строка, непустая после JS trim.
   * Типы строгие, без приведения. Лишние поля отбрасываются.
   */
  function validateEvent(value) {
    if (!isPlainObject(value)) {
      return null;
    }

    var id = value.id;
    if (typeof id !== 'string' || !ID_RE.test(id)) {
      return null;
    }

    var rev = value.rev;
    if (!isIntInRange(rev, 1, INT32_MAX)) {
      return null;
    }

    // Надгробие: deleted === true — требуется только id и rev.
    if (value.deleted === true) {
      return { id: id, rev: rev, deleted: true };
    }

    // Иначе deleted должен отсутствовать или быть строго false.
    if (Object.prototype.hasOwnProperty.call(value, 'deleted') && value.deleted !== false) {
      return null;
    }

    var ts = value.ts;
    if (!isIntInRange(ts, 0, INT32_MAX)) {
      return null;
    }

    var level = value.level;
    if (!isIntInRange(level, 1, 3)) {
      return null;
    }

    var title = value.title;
    if (typeof title !== 'string') {
      return null;
    }
    var trimmedTitle = title.trim();
    if (trimmedTitle === '') {
      return null;
    }

    return {
      id: id,
      rev: rev,
      ts: ts,
      level: level,
      title: trimmedTitle
    };
  }

  /*
   * Разбирает текст снимка: по одному значению JSON на непустую строку (LF/CRLF).
   * Пустые/пробельные строки игнорируются. Каждая нестандартная JSON-строка и
   * каждое невалидное событие считаются невалидными (invalid).
   *
   * Разрешение по точному id: среди валидных событий побеждает наибольшее rev;
   * при равном rev побеждает последняя валидная строка (включая удаления).
   * Старые, повторные и удалённые события не увеличивают счётчик invalid.
   * Побеждающие надгробия отбрасываются (их id не получают строку).
   *
   * Возвращает { rows, invalid }, где rows — массив точных объектов
   * {id, rev, ts, level, title}, отсортированный по level по возрастанию,
   * затем ts по убыванию, затем id по возрастанию в порядке кодовых единиц JS
   * (не locale).
   */
  function parse(text) {
    if (typeof text !== 'string') {
      text = text == null ? '' : String(text);
    }

    var lines = text.split(/\r\n|\r|\n/);
    var invalid = 0;

    // id -> { rev, event }. Побеждает наибольший rev; при равенстве — последний.
    var winners = new Map();

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (line.trim() === '') {
        continue; // пустая/пробельная строка — игнорируем, не считаем невалидной
      }

      var value;
      try {
        value = JSON.parse(line);
      } catch (err) {
        invalid++; // повреждённый JSON
        continue;
      }

      var event = validateEvent(value);
      if (event === null) {
        invalid++; // невалидное событие
        continue;
      }

      var current = winners.get(event.id);
      // replace при большем rev ИЛИ при равном rev (последняя строка побеждает).
      if (current === undefined || event.rev >= current.rev) {
        winners.set(event.id, { rev: event.rev, event: event });
      }
      // Менший rev (старое/повторное событие) не побеждает и не считается invalid.
    }

    var rows = [];
    winners.forEach(function (entry) {
      var event = entry.event;
      if (event.deleted === true) {
        return; // побеждающее надгробие отбрасываем
      }
      rows.push({
        id: event.id,
        rev: event.rev,
        ts: event.ts,
        level: event.level,
        title: event.title
      });
    });

    rows.sort(function (a, b) {
      if (a.level !== b.level) {
        return a.level - b.level; // level по возрастанию
      }
      if (a.ts !== b.ts) {
        return b.ts - a.ts; // ts по убыванию
      }
      // id по возрастанию в порядке кодовых единиц JS (не locale).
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

  /*
   * Фильтрация строк с сохранением порядка. Никогда не мутирует входные данные.
   *
   * rows   — массив строк (как возвращает parse).
   * filters — { term, level, open }:
   *   term  — строка, обрезается и приводится к нижнему регистру через toLowerCase;
   *           literal-поиск подстроки в title ИЛИ id (то же нижний регистр);
   *           пустой term матчит всё.
   *   level — число 0 (все) или точное 1..3.
   *   open  — boolean true скрывает подтверждённые строки.
   * acked  — массив точных строк-id подтверждённых инцидентов.
   *
   * Все предикаты применяются вместе (AND). Возвращается новый массив.
   */
  function select(rows, filters, acked) {
    var term = '';
    var level = 0;
    var open = false;

    if (filters != null) {
      if (typeof filters.term === 'string') {
        term = filters.term.trim().toLowerCase();
      }
      if (filters.level != null) {
        var parsedLevel = Number(filters.level);
        if (Number.isInteger(parsedLevel)) {
          level = parsedLevel;
        }
      }
      open = filters.open === true;
    }

    var ackedSet = new Set();
    if (Array.isArray(acked)) {
      for (var a = 0; a < acked.length; a++) {
        if (typeof acked[a] === 'string') {
          ackedSet.add(acked[a]);
        }
      }
    }

    var result = [];
    var source = Array.isArray(rows) ? rows : [];

    for (var i = 0; i < source.length; i++) {
      var row = source[i];
      if (row == null) {
        continue;
      }

      // level: 0 — все, иначе точное совпадение.
      if (level !== 0 && row.level !== level) {
        continue;
      }

      // open: true скрывает подтверждённые.
      if (open && ackedSet.has(row.id)) {
        continue;
      }

      // term: пустой матчит всё; иначе literal-подстрока в title или id.
      if (term !== '') {
        var titleLower = typeof row.title === 'string' ? row.title.toLowerCase() : '';
        var idLower = typeof row.id === 'string' ? row.id.toLowerCase() : '';
        if (titleLower.indexOf(term) === -1 && idLower.indexOf(term) === -1) {
          continue;
        }
      }

      result.push(row);
    }

    return result;
  }

  var Incidents = {
    parse: parse,
    select: select
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = Incidents;
  }
  global.Incidents = Incidents;
})(typeof globalThis !== 'undefined' ? globalThis : this);