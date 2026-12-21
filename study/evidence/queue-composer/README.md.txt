# Local persistent job queue (SQLite)

A small JSON-over-stdio job queue backed by SQLite. Each command is a fresh CLI process:

```sh
python3 -B cli.py DBPATH
```

Read one UTF-8 JSON object from stdin; write exactly one JSON value to stdout. All responses exit with code 0.

## Operations

### `put`

```json
{"op":"put","key":"job-key","payload":{"any":"json"},"ready":0,"priority":0,"limit":3}
```

- `key`: non-empty string (opaque, case-sensitive, not trimmed)
- `payload`: any JSON value
- `ready`, `priority`: signed 32-bit integers (default `0`)
- `limit`: positive integer (default `3`)

Returns `{"id":<positive int>,"created":<bool>}`. The first insert for a key wins; later puts with the same key return the original `id` and `created:false` without changing stored data (including after completion).

### `claim`

```json
{"op":"claim","now":100,"lease":30}
```

Atomically selects one eligible job or returns `{"job":null}`.

Ordering: highest `priority`, then lowest `ready`, then lowest `id`.

Returns:

```json
{
  "job": {
    "id": 1,
    "key": "job-key",
    "payload": {},
    "attempt": 1,
    "until": 130,
    "token": "hex-string"
  }
}
```

Each claim consumes one attempt (including reclaims after lease expiry). Expired leases become ready at `until` or dead when attempts are exhausted. Tokens are single-use per lease; reclaimed jobs get new tokens.

### `finish` / `fail`

```json
{"op":"finish","id":1,"token":"<lease token>","now":120}
{"op":"fail","id":1,"token":"<lease token>","now":120,"retry_at":200}
```

Require a matching active lease (`now < until`). Return `{"ok":true}` on success.

- `finish` marks the job done.
- `fail` reschedules at `max(retry_at, now)` or marks the job dead when the attempt limit is spent.

Missing jobs, wrong/expired tokens, or invalidated leases return `{"error":"stale"}` without mutation.

### `counts`

```json
{"op":"counts","now":100}
```

Returns live bucket sizes, applying lease expiration even if no claims occurred:

```json
{"waiting":0,"ready":1,"running":0,"done":0,"dead":0}
```

- **waiting**: idle, `ready > now`, attempts remain
- **ready**: idle, `ready <= now`, attempts remain
- **running**: active lease with `until > now`
- **done** / **dead**: terminal states

## Errors

Malformed JSON, unknown ops, wrong types, empty keys/tokens, or non-positive ids/limits/leases yield `{"error":"invalid"}`. Booleans are not integers.

Unknown fields on known operations are ignored.

## Guarantees

- Persistent SQLite storage with WAL mode and `busy_timeout` for up to 8 concurrent CLI processes on the same database.
- Caller-supplied integer clocks (`now`, `ready`, `lease`, etc.); time in valid calls is assumed nondecreasing.
- IDs increase strictly on successful creation.
- Unicode keys and nested JSON payloads are preserved.

## Tests

```sh
cd study/submissions/queue/d
python3 -B -m unittest test_jobs
```

Tests use temporary databases only.