"""Transactional SQLite job queue."""
import json
import secrets
import sqlite3
from contextlib import closing


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    payload TEXT NOT NULL,
    ready INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    max_attempts INTEGER NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'queued',
    until INTEGER,
    token TEXT
)
"""


def execute(path, request):
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        db.execute(SCHEMA)
        op = request["op"]
        if op == "put":
            return put(db, request)
        now = request["now"]
        if op in ("finish", "fail"):
            return settle(db, request, now)

        # Expiration changes the ordering timestamp even for unselected jobs.
        db.execute("""
            UPDATE jobs SET ready = until, until = NULL, token = NULL,
                state = CASE WHEN attempt >= max_attempts THEN 'dead' ELSE 'queued' END
            WHERE state = 'running' AND until <= ?
        """, (now,))
        if op == "claim":
            return claim(db, now, request["lease"])
        counts = dict.fromkeys(("waiting", "ready", "running", "done", "dead"), 0)
        for bucket, count in db.execute("""
            SELECT CASE WHEN state != 'queued' THEN state
                        WHEN ready <= ? THEN 'ready' ELSE 'waiting' END, COUNT(*)
            FROM jobs GROUP BY 1
        """, (now,)):
            counts[bucket] = count
        return counts


def put(db, request):
    key = json.dumps(request["key"])
    existing = db.execute("SELECT id FROM jobs WHERE key = ?", (key,)).fetchone()
    if existing:
        return {"id": existing["id"], "created": False}
    cursor = db.execute("""
        INSERT INTO jobs (key, payload, ready, priority, max_attempts)
        VALUES (?, ?, ?, ?, ?)
    """, (key, request["payload"], request["ready"],
          request["priority"], request["limit"]))
    return {"id": cursor.lastrowid, "created": True}


def claim(db, now, lease):
    row = db.execute("""
        SELECT * FROM jobs WHERE state = 'queued' AND ready <= ?
        ORDER BY priority DESC, ready, id LIMIT 1
    """, (now,)).fetchone()
    if row is None:
        return {"job": None}
    attempt = row["attempt"] + 1
    token = f"{row['id']}.{attempt}.{secrets.token_hex(16)}"
    until = now + lease
    db.execute("""
        UPDATE jobs SET state = 'running', attempt = ?, token = ?, until = ?
        WHERE id = ?
    """, (attempt, token, until, row["id"]))
    return {"job": dict(id=row["id"], key=json.loads(row["key"]),
                        payload=row["payload"], attempt=attempt,
                        until=until, token=token)}


def settle(db, request, now):
    row = db.execute("SELECT * FROM jobs WHERE id = ?", (request["id"],)).fetchone()
    if (row is None or row["state"] != "running" or row["until"] <= now
            or row["token"] != request["token"]):
        return {"error": "stale"}
    state, ready = "done", row["ready"]
    if request["op"] == "fail":
        state = "dead" if row["attempt"] >= row["max_attempts"] else "queued"
        ready = max(request["retry_at"], now)
    db.execute("""
        UPDATE jobs SET state = ?, ready = ?, token = NULL, until = NULL WHERE id = ?
    """, (state, ready, row["id"]))
    return {"ok": True}
