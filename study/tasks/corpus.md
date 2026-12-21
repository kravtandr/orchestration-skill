Build a reproducible offline release audit for a large pile of logs. Read only inputs/ and your submission files. Wait up to 45 seconds for inputs/READY if staging is still in progress. Use Python 3.9+ standard library, normal local tools permitted, no network. Write exactly @OUT@/audit.py, @OUT@/report.json, @OUT@/test_audit.py. No persistent scratch files, do not alter inputs. Use python3 -B.

Contract. python3 -B audit.py DIR SERVICE [SERVICE...] reads only regular files directly in DIR named A-*.log, B-*.log or C-*.log (case-sensitive). Never recurse. Ignore blank lines, lines starting with #, unrelated files and malformed records. Shards and records are unordered. UTF-8, LF or CRLF, no quoting or trimming. Valid records:
A: service|revision|build
B: build|pool|reserve
C: pool|epoch|used|worker
All identifiers are nonempty case-sensitive ASCII [A-Za-z0-9_-]+. Integers are 1 through 9 ASCII decimal digits, leading zeros allowed, reserve and used in [0,100]. Revision and epoch can be zero. No conflicts at equal numeric version, and at most one distinct valid B binding per build. Identical repeats allowed.

Take the highest numeric revision per requested service, join to B by that build, then to C by that pool using highest numeric epoch. Emit exactly one JSON object on stdout, exit 0. Only requested names as keys, collapse repeated arguments. Values [build,pool,worker,max(0,100-used-reserve)] with an integer last. Any missing link gives null for that service, never fall back to an older version. Missing tables are empty. Match exact names, including case. Read files incrementally, do not load a whole table or file. Memory should scale with requested names, not with all rows. You can make multiple passes. Must work in a plain read-only log directory from any working directory. No hardcoding the answer or shard count.

Generate report.json with your script on inputs for raven harbor ember iris lotus cedar pearl fern. Include meaningful self-contained unit tests on tiny independent data, run via python3 -B -m unittest test_audit from your directory. Verify and send one Orca report with evidence and any limitations. No questions.
