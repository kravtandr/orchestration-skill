"""One-shot comparisons. Run explicitly only (consumes ChatGPT subscription)."""

import datetime
import json
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = {
    "gaps": "Python 3.9, функция gaps(periods, lo, hi). Периоды занятости — одноразовый итератор неупорядоченных пар целых (a,b), полуинтервалы [a,b). Верни список кортежей максимальных свободных непустых полуинтервалов внутри [lo,hi) по возрастанию. Пустые и перевёрнутые периоды игнорировать. При hi<=lo верни []. Границы могут быть огромными. O(n log n).",
    "stock": "SQLite 3.35, один SELECT (можно WITH), таблицы products(id INTEGER PRIMARY KEY), changes(id INTEGER PRIMARY KEY, product INTEGER, at INTEGER, qty INTEGER, void INTEGER). Для каждого товара выведи id, qty на момент :t и дельту qty относительно предыдущей действующей записи. qty — снимок, NULL означает неизвестно, а не ноль; если нет данных или дельта неизвестна, соответствующее поле NULL. Учитывай только at<=:t и void=0, более поздняя запись при равном at имеет больший id. Сортировка по id товара.",
    "pool": "JavaScript CommonJS, module.exports = async function pool(xs, limit, fn). xs — массив; limit — положительное целое, иначе RangeError до вызовов fn. Вызывай fn(x,index) по порядку, не более limit одновременно, пополняя слот сразу после готовности, не батчами. При синхронном броске или отклонении промиса продолжай; вернуть в исходном порядке массив объектов {ok:true,value} или {ok:false,error} с исходным значением/причиной. Без зависимостей.",
    "review": """Ревью Python. Для каждого ошибочного варианта дай один минимальный контрпример, для корректных не давай. Контракт: взять первые n уникальных имён по порядку, n целое >=0, xs список непустых строк, дубликаты определять через casefold(), сохранять исходный регистр первого. Общая часть:
def pick(xs,n):
    out=[]; seen=set()
    for x in xs:
        if len(out)>=n: break
        if x.casefold() not in seen:
            seen.add(x.casefold()); out.append(x)
    return out
Независимые варианты: A без изменений; B обе casefold() заменить на lower(); C цикл по xs[:n]; D условие >= на ==; E условие остановки перенести сразу после out.append(x) внутри if; F аргумент seen.add заменить на x. Верни только JSON-объект с ключами ошибочных вариантов и значениями [xs,n], длина xs должна быть минимальной отдельно для каждого ключа.""",
    "money": """Python 3.9. Напиши allocate(total, weights): total — целое число копеек любого знака; weights — непустой список неотрицательных целых, хотя бы один положительный. Распредели abs(total) пропорционально весам: сначала вниз, оставшееся по одной копейке в порядке убывания дробных остатков, при равенстве по меньшему индексу. Восстанови знак, верни список целых в исходном порядке. Без округления через float и без изменения входа. Для недопустимых weights (включая bool, float как элементы) ValueError.""",
    "sessions": """SQLite 3.35. Один SELECT (можно WITH) по events(id INTEGER PRIMARY KEY, uid TEXT, ts INTEGER, kind TEXT). Для каждого пользователя разбей события на сессии в порядке ts,id. Новая сессия при разрыве строго больше 30 секунд с предыдущим событием или СРАЗУ ПОСЛЕ события kind='logout' (оно включается в старую сессию). ts — секунды. Отбрось NULL uid или ts до подсчёта. Верни uid, номер сессии с 1, min(ts), max(ts), количество событий, id последнего события. Сортировка uid, номер.""",
}
ORDERS = ("012", "120", "201", "210", "102", "021")
MODEL = "gpt-6.3-astra"


def prompt(task, arm):
    rules = ""
    if arm != "0":
        ref = {"1": "f88fd97", "2": "7f58ad6"}[arm]
        rules = sp.check_output(
            ["git", "show", ref + ":adaptive-orchestrator/SKILL.md"],
            cwd=HERE,
            text=True,
        )
    return (
        "Выполни автономно одну короткую задачу. Не используй инструменты, файлы, сеть, другие модели или установленные навыки. Действуют только инструкции ниже. Верни только исходник или запрошенный JSON без Markdown и пояснений.\n"
        + rules
        + "\nЗадание:\n"
        + TASKS[task]
    )


def run(task, arm):
    out = HERE / "data" / (task + arm)
    out.mkdir(parents=True)
    text = prompt(task, arm)
    meta = {
        "task": task,
        "arm": arm,
        "model_requested": MODEL,
        "bytes": len(text.encode()),
        "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    with tempfile.TemporaryDirectory() as d:
        args = [
            "codex",
            "exec",
            "--ignore-user-config",
            "--no-read-memories",
            "--no-subagents",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--web-search",
            "disabled",
            "--skip-git-repo-check",
            "--model",
            MODEL,
            "--effort",
            "medium",
            "--json",
            "-o",
            str(out / "answer.txt"),
            "-",
        ]
        start = time.monotonic()
        p = sp.run(
            args,
            cwd=d,
            input=text,
            text=True,
            capture_output=True,
            check=False,
            timeout=120,
        )
        meta["wall_s"] = round(time.monotonic() - start, 3)
        meta["code"] = p.returncode
        meta["tools"] = 0
        for line in p.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if "usage" in event:
                meta["usage"] = event["usage"]
            if event.get("type") == "item.started" and event.get("item", {}).get(
                "type"
            ) not in ("agent_message", "reasoning"):
                meta["tools"] += 1
        print(meta, flush=True)
        if p.returncode or not (out / "answer.txt").is_file():
            print(p.stderr[-420:], p.stdout[-400:])
            raise SystemExit(1)
        (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__" and sys.argv[1:] == ["--run"]:
    for task, order in zip(TASKS, ORDERS):
        for arm in order:
            run(task, arm)
