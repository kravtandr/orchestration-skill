# Persistent local job queue

This directory contains a Python 3.9+ standard-library job queue backed by one SQLite database. Each invocation is a fresh process. `DBPATH` is created on the first valid operation and may contain spaces.

## Usage

Run from this directory and supply exactly one UTF-8 JSON object on standard input:

```sh
printf '%s\n' '{"op":"put","key":"email:1","payload":{"to":"user@example.com"},"priority":5}' | python3 -B cli.py 'DBPATH'
printf '%s\n' '{"op":"claim","now":0,"lease":30}' | python3 -B cli.py 'DBPATH'
printf '%s\n' '{"op":"counts","now":0}' | python3 -B cli.py 'DBPATH'
```

Every response is one JSON value on standard output and the process exits with status 0, including `invalid` and `stale` responses. Unknown fields on known operations are ignored.

Operations:

- `put` requires a nonempty string `key` and a `payload`, which may be any JSON value. Optional `ready` and `priority` default to 0; optional positive `limit` defaults to 3. It returns `{"id":...,"created":true}` for a new key. Repeating the key returns its original ID with `created` false and leaves the job unchanged.
- `claim` requires integer `now` and positive integer `lease`. An eligible job is selected by descending priority, ascending ready time, then ascending ID. It returns the job with a 1-based `attempt`, lease end `until`, and unique `token`; if none is eligible it returns `{"job":null}`.
- `finish` requires positive `id`, nonempty `token`, and `now`. A current, unexpired lease is marked done and returns `{"ok":true}`.
- `fail` has the same lease requirements plus integer `retry_at`. It reschedules at `max(retry_at, now)` while attempts remain, or marks the job dead after its final attempt.
- `counts` requires `now` and returns exactly `waiting`, `ready`, `running`, `done`, and `dead`. Waiting jobs are queued with ready time greater than `now`; ready jobs are due.

All integer command fields must be signed 32-bit integers; booleans do not count as integers. Missing or wrongly typed fields, empty keys or tokens, nonpositive IDs, limits or leases, malformed JSON, non-object input, and unknown operations return `{"error":"invalid"}` without changing job data. A missing job or a wrong, superseded, or expired lease returns `{"error":"stale"}` without changing job data.

## Guarantees

- Jobs and attempts persist in SQLite. IDs are strictly increasing, keys are case-sensitive and opaque, and nested JSON payloads and Unicode survive round trips.
- A `BEGIN IMMEDIATE` transaction covers schema initialization and each complete operation. This serializes writers, makes selection and leasing atomic, prevents double leases, and supports up to eight concurrent processes sharing a new or existing database. SQLite's busy timeout is 30 seconds.
- Every claim consumes one attempt and creates a token containing the job ID and attempt number plus random data. Reclaiming or completing a lease invalidates its old token.
- At `now >= until`, `claim` and `counts` expire a running lease even if no claim occurred earlier. A job with attempts left becomes queued with its ready time set to the old `until`; otherwise it becomes dead.
- `finish` and `fail` accept only the matching current token while `now < until`. No wall clock is read: all time comparisons use caller-supplied nondecreasing ticks.

## Tests

```sh
python3 -B -m unittest test_jobs
```

The tests create temporary databases, invoke the CLI in fresh subprocesses, and cover persistence, idempotency, ordering, Unicode payloads, retries, expiry, stale tokens, validation, paths with spaces, and concurrent first use. They use no installs, network access, or external services.
