"""Self-contained read-only probe sent on stdin to python3 -I via SSH."""

import datetime
import hashlib
import json
import re
import subprocess
import time
import urllib.request

BASE = "qwen4-35b-a3b-w4a16"
ALIASES = {BASE + "-think": True, BASE + "-no-think": False}


def check(ok):
    if not ok:
        raise ValueError("Unsupported or ambiguous platform topology")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Redirect")


def get(path, port=30880):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with client.open("http://127.0.0.1:%d%s" % (port, path), timeout=2) as response:
        data = response.read(4_000_001)
    check(len(data) <= 4_000_000)
    return data.decode() if path == "/metrics" else json.loads(data)


def kube(ns, *args):
    return json.loads(
        subprocess.check_output(
            ["kubectl", "--request-timeout=2s", "-n", ns, "get", *args, "-o", "json"], timeout=3
        )
    )


def instance(ns, service, port):
    svc = kube(ns, "service", service)
    (p,) = svc["spec"]["ports"]
    check(p["nodePort"] == port and p["port"] == 8000)
    slices = kube(ns, "endpointslices", "-l", "kubernetes.io/service-name=" + service)
    (ep,) = [ep for sl in slices["items"] for ep in sl["endpoints"]]
    ref = ep["targetRef"]
    check(
        ep["conditions"]["ready"] is True
        and not ep["conditions"].get("terminating")
        and ref["kind"] == "Pod"
        and ref["namespace"] == ns
        and re.fullmatch("[a-z0-9.-]+", ref["name"])
    )
    pod = kube(ns, "pod", ref["name"])
    (c,) = pod["status"]["containerStatuses"]
    check(c["ready"] is True and pod["metadata"]["uid"] == ref["uid"] and c["containerID"])
    started = datetime.datetime.fromisoformat(
        c["state"]["running"]["startedAt"].replace("Z", "+00:00")
    )
    return hashlib.sha256((ref["uid"] + ":" + c["containerID"]).encode()).hexdigest()[
        :24
    ], started.timestamp()


def deployment():
    rows = get("/api/deployments")
    (d,) = [
        x
        for x in rows
        if x["status"] == "running" and set(ALIASES).intersection(x["litellm_aliases"] or [])
    ]
    name, ns, port = d["service_name"], d["namespace"], d["node_port"]
    check(all(re.fullmatch("[a-z0-9][a-z0-9-]*", v) for v in (name, ns)) and 30000 <= port <= 32767)
    check(
        set(ALIASES).issubset(d["litellm_aliases"])
        and d["endpoint_url"] == f"http://{name}.{ns}.svc.cluster.local:8000"
    )
    routes = get("/api/litellm/models")
    for alias, flag in ALIASES.items():
        (r,) = [m["litellm_params"] for m in routes if m["model_name"] == alias]
        check(
            r["api_base"] == d["endpoint_url"] + "/v1"
            and r["model"] == "hosted_vllm/" + BASE
            and r["chat_template_kwargs"]["enable_thinking"] is flag
        )
    return {
        key: d.get(key)
        for key in ("id", "namespace", "service_name", "node_port", "parallel_slots", "gpu_ids")
    }


def counters(text):
    values = {}
    for key, metric in [
        ("active", "num_requests_running"),
        ("queue", "num_requests_waiting"),
        ("kv", "kv_cache_usage_perc"),
    ]:
        (line,) = [s for s in text.splitlines() if s.startswith("vllm:" + metric + "{")]
        labels, val = line.split("} ")
        check(f'model_name="{BASE}"' in labels and 'engine="0"' in labels)
        value = float(val)
        check(0 <= value <= (1 if key == "kv" else 1000000))
        if key != "kv":
            check(value.is_integer())
            value = int(value)
        values[key] = value
    return values


def probe():
    d = deployment()
    port = d["node_port"]
    source = (d["namespace"], d["service_name"], port)
    identity, started = instance(*source)
    (model,) = get("/v1/models", port)["data"]
    check(model["id"] == BASE)
    gpu = get("/api/gpus/status")
    ids = set(d["gpu_ids"])
    selected = [g for g in gpu["gpus"] if g["index"] in ids]
    check(
        gpu["available"]
        and ids
        and {g["index"] for g in selected} == ids
        and all(
            not g.get("error")
            and type(g["utilization_pct"]) in (int, float)
            and 0 <= g["utilization_pct"] <= 100
            for g in selected
        )
    )
    stats = counters(get("/metrics", port))
    sampled = time.time()
    check(instance(*source) == (identity, started) and deployment() == d)
    return dict(
        stats,
        ts=sampled,
        engine=identity,
        engine_started=started,
        gpu_pct=max(g["utilization_pct"] for g in selected),
        context=model["max_model_len"],
        parallel=d.get("parallel_slots"),
    )


if __name__ == "__main__":
    print(json.dumps(probe(), allow_nan=False))
