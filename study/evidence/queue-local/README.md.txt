# Local persistent job queue (submission b)

A small persistent job queue built from scratch on the Python 3.9+ standard
library and SQLite. One directory, two modules, no installs, no network, no
background processes.

## Files

| File          | Role                                                        |
|---------------|-------------------------------------------------------------|
| `cli.py`      | Process entry point: one JSON request on stdin, one JSON response on stdout. Validation and dispatch. |
| `store.py`    | SQLite storage engine: schema, transactions, claim/expire/finish/fail/counts logic. |
| `test_jobs.py`| Executable contract tests (unittest), temporary databases only. |
| `README.md`   | This file. |

## Usage

Each command runs in a **fresh process**:

```sh
python3 -B cli.py DBPATH
```

- `DBPATH` is any path (spaces allowed); the file is created on first use if
  it does not exist.
- Exactly one UTF-8 JSON object is read from **stdin**.
- Exactly one JSON value is printed to **stdout** (one line).
- Exit code is always **0**, including for errors.
- `-B` prevents `__pycache__` writes; nothing outside `DBPATH` is touched.

### Operations

```jsonc
{"op":"put","key":"nonempty string","payload":<any JSON>,
 "ready":0,"priority":0,"limit":3}          // optional fields shown at defaults
  -> {"id": <positive int>, "created": <bool>}

{"op":"claim","now":<int>,"lease":<positive int>}
  -> {"job": null}
  -> {"job": {"id":..,"key":..,"payload":..,"attempt":<1-based>,"until":<now+lease>,"token":<nonempty string>}}

{"op":"finish","id":<positive int>,"token":"nonempty","now":<int>}
  -> {"ok": true}            // or {"error":"stale"}

{"op":"fail","id":<positive int>,"token":"nonempty","now":<int>,"retry_at":<int>}
  -> {"ok": true}            // or {"error":"stale"}

{"op":"counts","now":<int>}
  -> {"waiting":n,"ready":n,"running":n,"done":n,"dead":n}
```

Example:

```sh
echo '{"op":"put","key":"resize","payload":{"w":800},"priority":5}' | python3 -B cli.py q.db
echo '{"op":"claim","now":100,"lease":30}' | python3 -B cli.py q.db
```

## Guarantees

**Keys and ids.** The first `put` for a key wins. Repeated valid puts with
the exact same case-sensitive key always return the same `id` with
`created:false` and change nothing — including after the job is done, dead or
expired. Creation ids strictly increase (SQLite `AUTOINCREMENT`). Keys are
opaque: never trimmed, never normalized, case-sensitive.

**Payloads.** Arbitrary JSON (including nested objects/arrays and Unicode)
round-trips unchanged through `put` -> `claim`.

**Claim order.** Highest `priority` first, then lowest `ready`, then lowest
`id`. A job is eligible only when `ready <= now` and it is not currently
leased. `claim` is atomic (`BEGIN IMMEDIATE`): two concurrent claims never
lease the same job twice; the loser gets `{"job":null}` or the next job.

**Attempts and leases.** Every claim, including a reclaim, consumes one
attempt (`attempt` is 1-based). A running job with `now >= until` becomes
eligible again with `ready` set to its old `until`, or becomes `dead` when
its attempt budget (`limit`) is spent. Expiration is applied lazily by both
`claim` and `counts`, so `counts` reflects expirations even with no
intervening claim. A new claim mints a fresh unique token; the old token
never works again.

**finish / fail.** Both require the job to exist, be `running`, present the
matching current lease token, and be called with `now < until`. Any other
case (missing job, wrong/stale/expired token, expired lease) returns
`{"error":"stale"}` and mutates nothing. `finish` marks the job `done`.
`fail` reschedules at `ready = max(retry_at, now)`, or marks the job `dead`
when the attempt limit is spent.

**counts.** Buckets as of `now`: `waiting` = not yet due (`ready > now`),
`ready` = due (`ready <= now`), plus `running`, `done`, `dead`. Time for all
valid calls is expected to be nondecreasing (clocks are caller-supplied
integer ticks).

**Validation.** Unknown op, malformed JSON, non-object input, missing or
wrongly typed required/optional fields, empty key or token, nonpositive
`id`/`limit`/`lease`, and integers outside the signed 32-bit range all return
`{"error":"invalid"}` without data changes. Booleans are **not** integers.
Unknown extra fields on known ops are ignored.

**Concurrency.** Up to 8 concurrent CLI processes sharing the same database —
including at first use (schema creation) — work without races or lock errors.
Every mutation runs in an immediate transaction; a 60 s busy timeout absorbs
write contention; WAL journaling is enabled when the filesystem supports it.

## Tests

From this directory:

```sh
python3 -B -m unittest test_jobs
```

38 tests cover: put idempotence and id monotonicity, Unicode/nested payloads,
claim ordering, attempt accounting, lease expiry/requeue/dead transitions,
token rotation, stale `finish`/`fail` without mutation, all `counts` buckets
including expiration without claims, the full validation matrix, 32-bit
boundaries, and concurrency (8 simultaneous processes for first-use puts,
duplicate puts, single-winner claims, and finish-vs-fail races). All tests
use temporary databases only.
