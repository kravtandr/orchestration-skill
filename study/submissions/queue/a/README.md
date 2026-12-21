# Local job queue

Run in this directory with Python 3.9+ and its standard SQLite module.
Each invocation reads one UTF-8 JSON object and prints one JSON response.
Use the same database path across invocations. Its parent directory must exist.

```sh
python3 -B cli.py 'my queue.db' <<<'{"op":"put","key":"build","payload":{"target":"日本語"},"priority":2}'
python3 -B cli.py 'my queue.db' <<<'{"op":"claim","now":0,"lease":10}'
python3 -B cli.py 'my queue.db' <<<'{"op":"counts","now":1}'
```

In Bash, replace TOKEN with the returned token and use the claimed id.
Choose one of the following commands while the lease is active.

```sh
python3 -B cli.py 'my queue.db' <<<'{"op":"finish","id":1,"token":"TOKEN","now":2}'
python3 -B cli.py 'my queue.db' <<<'{"op":"fail","id":1,"token":"TOKEN","now":2,"retry_at":12}'
```

- Keys are exact, nonempty strings. The first valid put retains its payload and settings forever. Rows are retained even after completion, so SQLite row ids increase and keys stay reserved. Defaults are ready 0, priority 0 and limit 3.
- Supply nondecreasing integer ticks. Command integers are signed 32-bit. Id, lease and limit must be positive. Unknown fields are ignored. Invalid requests return `{"error":"invalid"}` before opening SQLite. Contract errors exit successfully.
- Claims choose the highest priority due job, breaking ties by earliest ready time then smallest id. An empty result is `{"job":null}`. Every lease spends an attempt. Only its current token works strictly before the deadline. Other acknowledgments return `{"error":"stale"}`.
- Failure schedules a retry at the later of now and retry_at. Expiration schedules it at the deadline. Both exhaust the job when its attempt limit is reached. Claims and counts process expiration inside the same transaction. Counts include waiting, ready, running, done and dead.
- SQLite serializes writers from schema creation through commit using BEGIN IMMEDIATE with a 30-second lock timeout. Use a writable local filesystem with SQLite locking. A worker can continue external work after expiry, so make side effects idempotent. The queue cannot guarantee exactly-once external effects.

Run `python3 -B -m unittest test_jobs` here. Tests invoke fresh CLI processes against temporary databases, including eight concurrent callers.
