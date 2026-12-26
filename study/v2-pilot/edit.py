"""Separate CLI series with workspace tools. Only --run initiates billed subscription usage."""

import datetime
import json
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

from run import HERE, MODEL

CASES = {
    "cursor": (
        """def page(items, after, size):
    rows = sorted(items, key=lambda row: row['ts'], reverse=True)
    if after:
        rows = [row for row in rows if row['ts'] < after[0]]
    batch = rows[:size]
    token = (batch[-1]['ts'],batch[-1]['id']) if len(batch)==size else None
    return batch,token
""",
        """Исправь page: items — произвольный одноразовый итератор dict, ts и id целые, id уникален. Порядок ts по убыванию, id по возрастанию. after=None или пара (ts,id), включая отсутствующую в данных; продолжать строго после неё. Возвращай (список до size записей, курсор по последней записи либо None, если продолжения нет). size должен быть положительным int, не bool; иначе ValueError. Не меняй входные записи.""",
    ),
    "csv": (
        """def dump(rows, stream):
    data = list(rows)
    stream.write('name,amount\\n')
    for name, cents in data:
        stream.write(f'{name},{cents/100:.2f}\\n')
""",
        """Исправь потоковый экспорт dump: rows — одноразовый итератор пар (имя-строка, целые копейки произвольной величины и знака), stream текстовый с newline="". Валидный CSV с заголовком name,amount, разделитель запятая, кавычки по правилам CSV, конец записи CRLF. В имени могут быть переводы строк любого вида. Сумма десятичная с точкой и ровно двумя знаками. Заголовок писать до чтения данных и каждую строку до получения следующей, поток не закрывать.""",
    ),
}


def run(task, a):
    target = HERE / "edits" / (task + a)
    target.mkdir(parents=True)
    seed, brief = CASES[task]
    skill = (
        sp.check_output(
            ["git", "show", "7f58ad6:adaptive-orchestrator/SKILL.md"],
            text=True,
            cwd=HERE,
        )
        if a == "2"
        else ""
    )
    prompt = (
        "Временный проект. Работай только в нём, без сети, других агентов, глобальных навыков или git. Инструкции для этой работы:\n"
        + skill
        + "\nЗадача (Python 3.9, стандартная библиотека): "
        + brief
        + " Измени только core.py и создай test_core.py с регрессионными unittest. Запусти python3 -B -m unittest. В конце одно предложение."
    )
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        (work / "core.py").write_text(seed)
        args = [
            "codex",
            "exec",
            "--ignore-user-config",
            "--no-read-memories",
            "--no-subagents",
            "--ephemeral",
            "--sandbox",
            "workspace-write",
            "--web-search",
            "disabled",
            "--skip-git-repo-check",
            "--model",
            MODEL,
            "--effort",
            "medium",
            "--json",
            "-",
        ]
        meta = {
            "task": task,
            "arm": a,
            "model_requested": MODEL,
            "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "tools": 0,
        }
        t = time.monotonic()
        p = sp.run(
            args,
            input=prompt,
            cwd=d,
            text=True,
            capture_output=True,
            check=False,
            timeout=150,
        )
        meta["wall_s"] = round(time.monotonic() - t, 3)
        for line in p.stdout.splitlines():
            e = json.loads(line)
            if "usage" in e:
                meta["usage"] = e["usage"]
            if (
                e.get("type") == "item.completed"
                and e["item"]["type"] == "command_execution"
            ):
                meta["tools"] += 1
        print(meta, flush=True)
        if p.returncode:
            print(p.stderr[-300:])
            raise SystemExit(1)
        for name in ["core.py", "test_core.py"]:
            if (work / name).is_file() and not (work / name).is_symlink():
                (target / (name + ".txt")).write_bytes((work / name).read_bytes())
        (target / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__" and sys.argv[1:] == ["--run"]:
    for task, order in zip(CASES, ["20", "02"]):
        for a in order:
            run(task, a)
