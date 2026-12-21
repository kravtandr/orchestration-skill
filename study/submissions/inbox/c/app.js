(function () {
  "use strict";

  var STORAGE_KEY = "incident-triage.state.v1";
  var model = window.Incidents;
  var rows = [];
  var acknowledgments = new Map();
  var undoStack = [];
  var filters = { term: "", level: 0, open: false };

  var elements = {
    draft: document.getElementById("draft"),
    apply: document.getElementById("apply"),
    notice: document.getElementById("notice"),
    search: document.getElementById("search"),
    level: document.getElementById("level"),
    open: document.getElementById("open"),
    summary: document.getElementById("summary"),
    undo: document.getElementById("undo"),
    empty: document.getElementById("empty"),
    list: document.getElementById("list")
  };

  function saveState() {
    try {
      window.localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          rows: rows,
          acknowledgments: Array.from(acknowledgments, function (entry) {
            return { id: entry[0], rev: entry[1] };
          }),
          filters: filters
        })
      );
    } catch (error) {
      return;
    }
  }

  function restoreState() {
    var stored;
    try {
      stored = window.localStorage.getItem(STORAGE_KEY);
    } catch (error) {
      return false;
    }
    if (stored === null) {
      return false;
    }

    try {
      var state = JSON.parse(stored);
      if (!state || typeof state !== "object" || !Array.isArray(state.rows)) {
        return false;
      }

      var restored = model.parse(
        state.rows
          .map(function (row) {
            return JSON.stringify(row);
          })
          .join("\n")
      );
      if (restored.invalid !== 0) {
        return false;
      }
      rows = restored.rows;

      if (Array.isArray(state.acknowledgments)) {
        state.acknowledgments.forEach(function (entry) {
          if (!entry || typeof entry.id !== "string" || !Number.isInteger(entry.rev)) {
            return;
          }
          var matchingRow = rows.find(function (row) {
            return row.id === entry.id && row.rev === entry.rev;
          });
          if (matchingRow) {
            acknowledgments.set(entry.id, entry.rev);
          }
        });
      }

      if (state.filters && typeof state.filters === "object") {
        if (typeof state.filters.term === "string") {
          filters.term = state.filters.term;
        }
        if (
          Number.isInteger(state.filters.level) &&
          state.filters.level >= 0 &&
          state.filters.level <= 3
        ) {
          filters.level = state.filters.level;
        }
        if (typeof state.filters.open === "boolean") {
          filters.open = state.filters.open;
        }
      }
      return true;
    } catch (error) {
      rows = [];
      acknowledgments.clear();
      filters = { term: "", level: 0, open: false };
      return false;
    }
  }

  function formatTimestamp(timestamp) {
    var date = new Date(timestamp * 1000);
    return {
      machine: date.toISOString(),
      readable: date.toLocaleString("ru-RU", {
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      })
    };
  }

  function createIncident(row) {
    var item = document.createElement("li");
    item.className = "incident level-" + row.level;
    item.dataset.id = row.id;

    var main = document.createElement("div");
    main.className = "incident-main";

    var meta = document.createElement("div");
    meta.className = "incident-meta";

    var level = document.createElement("span");
    level.className = "level-badge";
    level.textContent = "Уровень " + row.level;

    var timestamp = formatTimestamp(row.ts);
    var time = document.createElement("time");
    time.dateTime = timestamp.machine;
    time.textContent = timestamp.readable;

    var title = document.createElement("h3");
    title.textContent = row.title;

    var id = document.createElement("code");
    id.className = "incident-id";
    id.textContent = row.id;

    var acknowledged = acknowledgments.get(row.id) === row.rev;
    var button = document.createElement("button");
    button.type = "button";
    button.className = "ack-button";
    button.dataset.action = "ack";
    button.setAttribute("aria-pressed", acknowledged ? "true" : "false");
    button.setAttribute(
      "aria-label",
      (acknowledged ? "Снять подтверждение: " : "Подтвердить: ") + row.id
    );
    button.textContent = acknowledged ? "Подтверждено" : "Подтвердить";

    meta.append(level, time);
    main.append(meta, title, id);
    item.append(main, button);
    return item;
  }

  function render() {
    var ackedIds = Array.from(acknowledgments.keys());
    var visible = model.select(rows, filters, ackedIds);
    var unacknowledged = rows.reduce(function (count, row) {
      return count + (acknowledgments.get(row.id) === row.rev ? 0 : 1);
    }, 0);

    elements.summary.textContent = visible.length + "/" + rows.length + "/" + unacknowledged;
    elements.undo.disabled = undoStack.length === 0;
    elements.list.replaceChildren();
    visible.forEach(function (row) {
      elements.list.append(createIncident(row));
    });

    elements.empty.hidden = visible.length !== 0;
    if (rows.length === 0) {
      elements.empty.textContent = "Инциденты не загружены. Вставьте снимок и нажмите «Применить».";
    } else {
      elements.empty.textContent = "Нет инцидентов, соответствующих фильтрам.";
    }
  }

  function applySnapshot() {
    var result = model.parse(elements.draft.value);
    if (result.rows.length === 0 && result.invalid > 0) {
      elements.notice.textContent =
        "Снимок отклонён: нет действительных записей. Некорректных записей: " + result.invalid + ".";
      return;
    }

    var survivingAcknowledgments = new Map();
    result.rows.forEach(function (row) {
      if (acknowledgments.get(row.id) === row.rev) {
        survivingAcknowledgments.set(row.id, row.rev);
      }
    });

    rows = result.rows;
    acknowledgments = survivingAcknowledgments;
    undoStack = [];
    elements.notice.textContent = "Некорректных записей: " + result.invalid;
    saveState();
    render();
  }

  function toggleAcknowledgment(id) {
    var row = rows.find(function (candidate) {
      return candidate.id === id;
    });
    if (!row) {
      return;
    }

    var wasAcknowledged = acknowledgments.get(row.id) === row.rev;
    undoStack.push({ id: row.id, rev: row.rev, acknowledged: wasAcknowledged });
    if (wasAcknowledged) {
      acknowledgments.delete(row.id);
    } else {
      acknowledgments.set(row.id, row.rev);
    }
    saveState();
    render();

    var visibleButtons = elements.list.querySelectorAll('button[data-action="ack"]');
    for (var index = 0; index < visibleButtons.length; index += 1) {
      var item = visibleButtons[index].closest("[data-id]");
      if (item && item.dataset.id === id) {
        visibleButtons[index].focus();
        return;
      }
    }
    elements.undo.focus();
  }

  function undoToggle() {
    var action = undoStack.pop();
    if (!action) {
      return;
    }

    var row = rows.find(function (candidate) {
      return candidate.id === action.id && candidate.rev === action.rev;
    });
    if (row) {
      if (action.acknowledged) {
        acknowledgments.set(action.id, action.rev);
      } else {
        acknowledgments.delete(action.id);
      }
    }
    saveState();
    render();
    if (!elements.undo.disabled) {
      elements.undo.focus();
    } else {
      elements.apply.focus();
    }
  }

  var restored = restoreState();
  elements.search.value = filters.term;
  elements.level.value = String(filters.level);
  elements.open.checked = filters.open;
  if (restored && rows.length > 0) {
    elements.notice.textContent = "Данные восстановлены.";
  }
  render();

  elements.apply.addEventListener("click", applySnapshot);
  elements.search.addEventListener("input", function () {
    filters.term = elements.search.value;
    saveState();
    render();
  });
  elements.level.addEventListener("change", function () {
    filters.level = Number(elements.level.value);
    saveState();
    render();
  });
  elements.open.addEventListener("change", function () {
    filters.open = elements.open.checked;
    saveState();
    render();
  });
  elements.list.addEventListener("click", function (event) {
    var button = event.target.closest('button[data-action="ack"]');
    if (!button || !elements.list.contains(button)) {
      return;
    }
    var item = button.closest("[data-id]");
    if (item) {
      toggleAcknowledgment(item.dataset.id);
    }
  });
  elements.undo.addEventListener("click", undoToggle);
})();
