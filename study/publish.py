"""Validate the fixed December study and build a small, offline public snapshot. No live CLI."""

import argparse
from collections import Counter
from functools import lru_cache
import json
from statistics import median

import context
import impact
from field_wave import FILES, PART, ROOT, digest

OUT = ROOT.parent / "adaptive-orchestrator/config/field-study.json"
ROUTES = {
    "astra": "codex/gpt-6.3-astra",
    "local": "opencode2/litellm/qwen4-35b-a3b-w4a16-think",
    "kimi": "kimi/kimi-code/k3.1-pro-highspeed",
    "composer": "cursor/composer-2.5",
}
DEV = {"queue": 14, "quota": 14, "browser": 16, "corpus": 14, "inbox": 17}
LINKS = ("small", "long", "deep", "cross", "wide", "far", "recross")
CODE = ("code", "inverse", "recode")
SOLO = ("inbox", "solo2", "solo3")
TEAMS = ("team", "team2", "team3")
FAULTS = {
    "validation": (
        "id_size",
        "id_chars",
        "coerce_rev",
        "rev_max",
        "level_min",
        "delete_type",
        "blank_title",
        "bad_json",
    ),
    "resolution": (
        "last_rev",
        "first_tie",
        "ignore_delete",
        "no_restore",
        "trim_title",
        "severity",
        "time",
        "id_sort",
    ),
    "selection": (
        "no_id",
        "no_title",
        "term_case",
        "term_trim",
        "ignore_level",
        "ignore_ack",
        "ack_case",
        "alias",
    ),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read():
    return json.loads((ROOT / "results.json").read_text())


def bundle(name, row):
    """Restore only contract files. Rejected copies are kept as inert text."""
    tag = name.split("-")[0]
    task = row["task"]
    require(task in FILES and set(row["files"]) == set(FILES[task]), name)
    require(row["slot"] in list("abcd") and tag.isalnum() and name.replace("-", "").isalnum(), name)
    slot = "app" if tag in TEAMS else row["slot"]
    source = ROOT / "submissions" / tag / slot
    suffix = ""
    if row["verdict"] != "accepted":
        source = ROOT / "evidence" / name
        suffix = ".txt"
    files = {}
    for key, sha in row["files"].items():
        p = source / (key + suffix)
        require(p.resolve() == p and p.is_file(), str(p))
        files[key] = p.read_bytes()
        require(digest(files[key]) == sha, f"Изменён файл {name}/{key}")
    require(sum(map(len, files.values())) == row["bytes"], name)
    return files


@lru_cache(None)
def generated(n, seed, isolated):
    return context.brief(n, seed, isolated).encode(), context.create(n, seed)[2]


def brief(name, row):
    tag = name.split("-")[0]
    if "n" in row:
        return generated(row["n"], row["seed"], row["mode"] == "ask")[0]
    if tag in CODE:
        return impact.payload(tag).encode()
    task = row["task"]
    template = "inbox" if task in PART else task
    path = ROOT / "tasks" / (template + ".md") if tag != "legacy" else ROOT / "evidence/legacy.md.txt"
    slot = "app" if tag in TEAMS else row["slot"]
    return (
        path.read_text()
        .replace("@OUT@", f"study/submissions/{tag}/{slot}")
        .replace("@PART@", PART.get(task, ""))
        .encode()
    )


def validate(data):
    attempts = data["attempts"]
    expected = {f"{k}-{r}" for k in (*DEV, *LINKS[:4], *CODE[:2]) for r in ROUTES}
    expected.update(f"{t}-{r}" for t in TEAMS for r in ("astra", "kimi"))
    expected.update(
        (
            "wide-kimi",
            "far-kimi",
            "far-local",
            "recross-composer",
            "recode-composer",
            "draft",
            "legacy-astra",
            "repair-composer",
            "medask",
            "deepask",
            "xlask",
            "solo2-astra",
            "solo3-astra",
        )
    )
    require(set(attempts) == expected and set(data["pairs"]) == set(TEAMS), "Неполная серия")
    for key, sha in data["frozen"].items():
        p = ROOT / key
        require(p.resolve() == p and ROOT in p.parents and digest(p.read_bytes()) == sha, key)
    for name, x in attempts.items():
        if name != "draft":
            body = brief(name, x)
            require(digest(body) == x["brief_sha256"], "Задание изменено " + name)
            if "files" not in x:
                require(len(body) == x["bytes"], name)
        if name == "xlask":
            require(x["verdict"] == "infra" and "rows" not in x and x["proof"] == "unconfirmed", name)
            continue
        route = "local" if x["mode"] == "ask" else name.split("-")[-1]
        require(ROUTES[route].split("/", 1)[1] == x["model"], name)
        require(x["proof"] == ("launch" if route == "composer" else "verified"), name)
        require(x.get("effort", "default") == ("medium" if route == "astra" else "default"), name)
        require(x["wall_s"] > 0, name)
        if "files" in x:
            bundle(name, x)
            task = {"core": "inbox", "panel": "inbox", "repair": "browser"}.get(x["task"], x["task"])
            require(
                len(x["groups"]) == DEV[task] and all(type(v) is bool for v in x["groups"].values()),
                name,
            )
            passed = all(x["groups"].values())
            if task in ("inbox", "browser"):
                require(len(x["webkit"]) == (10 if task == "inbox" else 16), name)
                passed = passed and all(x["webkit"].values())
            if task == "browser":
                passed = passed and all(all(s.values()) for s in x["navigation"].values())
            if task == "queue":
                p = x["pressure"]
                passed = (
                    passed
                    and p["cold"] == {"ok": 24}
                    and p["numbers"]
                    and p["int32"]
                    and p["strict_invalid"]
                )
            require(passed == (x["verdict"] == "accepted"), "Вердикт не совпадает " + name)
        elif "answer" in x:
            result = (
                impact.score(x["answer"])
                if "cases" in x
                else context.score(x["answer"], generated(x["n"], x["seed"], False)[1])
            )
            require(all(x[k] == v for k, v in result.items()), "Ошибка оценки " + name)
            require(x["protocol"]["reports"] >= 1, name)
        elif name != "draft":
            require(x["mode"] == "ask" and x["rows"] == 8 and x["fields"] == 32, name)
    for key in TEAMS:
        a, b = (attempts[key + "-" + r] for r in ("astra", "kimi"))
        require(
            a["groups"] == b["groups"]
            and a["webkit"] == b["webkit"]
            and not set(a["files"]).intersection(b["files"]),
            key,
        )
        p = data["pairs"][key]
        require(
            abs(p["worker_sum_s"] - a["wall_s"] - b["wall_s"]) < 0.002
            and abs(p["wall_s"] - max(a["wall_s"], b["wall_s"])) <= p["launch_gap_s"] + 0.002,
            key,
        )


def dev_row(x):
    groups = x["groups"]
    r = dict(
        s=x["wall_s"],
        check_s=x["grade_s"],
        passed=sum(groups.values()),
        total=len(groups),
        accepted=x["verdict"] == "accepted",
    )
    if "max_input" in x:
        r["peak_input"] = x["max_input"]
    if not all(groups.values()):
        r["missed"] = [k for k, v in groups.items() if not v]
    if "pressure" in x:
        p = x["pressure"]
        r["extra"] = dict(cold=p["cold"]["ok"], strict=p["strict_invalid"], numbers=p["numbers"])
    return r


def reading(x):
    r = dict(bytes=x["bytes"], s=x.get("wall_s", x.get("elapsed_s")))
    if x["verdict"] == "infra":
        return dict(r, infra=True)
    r.update(
        passed=x.get("rows", x.get("groups_complete")),
        total=12 if "cases" in x else 8,
        fields=x["fields"],
    )
    for k in ("first_input", "correction", "mismatch", "delivery"):
        if k in x:
            r[k] = x[k]
    if x.get("protocol", {}).get("other"):
        r["excluded"] = True
    if "timing" in x:
        r.update({key: x["timing"][key] for key in ("first_token_s", "stream_tps", "length_stops")})
    return r


def profile(attempts, route):
    by_tag = {k.split("-")[0]: v for k, v in attempts.items() if v["profile"] == route}
    base = by_tag["queue"]
    result = dict(
        proof=base["proof"],
        effort=base["effort"],
        development={k: dev_row(by_tag[k]) for k in DEV},
        context={k: reading(by_tag[k]) for k in LINKS if k in by_tag},
        code={k: reading(by_tag[k]) for k in CODE if k in by_tag},
    )
    if route == "local":
        v = [r["stream_tps"] for r in result["context"].values()]
        result["stream"] = dict(n=len(v), median_tps=median(v), min_tps=min(v), max_tps=max(v))
        result["isolated"] = {
            k: reading(attempts[t])
            for k, t in (("long", "medask"), ("deep", "deepask"), ("wide", "xlask"))
        }
    return result


def volume(rows):
    return dict(
        output=median(r["output_tokens"] for r in rows),
        uncached_input=median(r["input_tokens"] - r["cache_tokens"] for r in rows),
    )


def strategy(data, tags, pair):
    jobs = data["attempts"]
    codex = [jobs[tag + "-astra"] for tag in tags]
    timings = [data["pairs"][tag] for tag in tags] if pair else codex
    wall = [row["wall_s"] for row in timings]
    result = dict(
        wall_s=wall,
        median_s=median(wall),
        codex=volume(codex),
        check_s=[row["grade_s"] for row in timings],
        accepted=sum(row["verdict"] == "accepted" for row in codex),
    )
    if pair:
        kimi = [jobs[tag + "-kimi"] for tag in tags]
        result.update(
            kimi=volume(kimi),
            core_s=[x["wall_s"] for x in kimi],
            ui_s=[x["wall_s"] for x in codex],
            worker_sum_s=[x["worker_sum_s"] for x in timings],
        )
    return result


def follow_up(profiles):
    mutations = json.loads((ROOT / "mutations.json").read_text())
    require(
        digest((ROOT / "checks/mutants.cjs").read_bytes()) == mutations["script"],
        "Изменён набор мутаций",
    )
    apps = json.loads((ROOT / "usability.json").read_text())["records"]
    keys = {k for group in FAULTS.values() for k in group}

    def inspect(tag):
        row = mutations["suites"][tag]
        scores = row["detected"]
        require(set(scores) == keys and all(type(v) is bool for v in scores.values()), tag)
        return dict(
            tests=row["tests"],
            detected=sum(scores.values()),
            total=len(keys),
            groups={name: sum(scores[k] for k in group) for name, group in FAULTS.items()},
        )

    for route, model in ROUTES.items():
        name = "inbox-" + route
        metrics = inspect(name)
        ui = apps[name]
        require(set(ui) == {"360", "1280"}, name)
        metrics["keyboard"] = all(x["focusKept"] and x["tabNext"] for x in ui.values())
        metrics["contrast"] = all(not x["rules"].get("color-contrast") for x in ui.values())
        profiles[model]["test_quality"] = metrics
    return {
        key: [inspect(tag + "-" + route)["detected"] for tag in tags]
        for key, tags, route in (("solo", SOLO, "astra"), ("pair", TEAMS, "kimi"))
    }


def build(data):
    validate(data)
    a = data["attempts"]
    meta = dict(
        date=data["date"],
        attempts=len(a),
        proof=dict(Counter(x["proof"] for x in a.values())),
        code_files=len(impact.snapshot()),
        corpus_bytes=sum(map(len, context.shards().values())),
    )
    repair = a["repair-composer"]
    comparisons = dict(
        solo=strategy(data, SOLO, False),
        pair=strategy(data, TEAMS, True),
        navigation=dict(
            draft_s=a["draft"]["wall_s"],
            after_draft_s=a["legacy-astra"]["wall_s"],
            repair_s=repair["wall_s"],
            passed=sum(repair["groups"].values()),
            extra_passed=sum(repair["navigation"]["chromium"].values()),
            extra_total=len(repair["navigation"]["chromium"]),
        ),
    )
    profiles = {model: profile(a, route) for route, model in ROUTES.items()}
    comparisons["mutations"] = follow_up(profiles)
    return dict(meta=meta, profiles=profiles, comparisons=comparisons)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(build(read()), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if args.check:
        if not OUT.is_file() or OUT.read_text() != output:
            raise SystemExit("Сверьте исходные измерения и запустите python3 -B study/publish.py")
        print("Задания, ответы, файлы решений и карточки проверены.")
    else:
        OUT.write_text(output)
        print(OUT.relative_to(ROOT.parent))
