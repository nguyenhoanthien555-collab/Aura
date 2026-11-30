# Yuna SQLite Memory inventory

Run the SQLx preflight before changing or copying the legacy Memory
schema. Give it the path to an existing SQLite file.

```powershell
cargo run --locked -q -p yuna-memory -- data/memory.db
```

The command opens one read-only connection and reports the application
and user versions, journal mode, integrity result, foreign-key violation
count, schema object counts and row counts. It reads the committed state
from a single snapshot, including committed WAL changes. Logical row
counts cover ordinary and virtual tables and skip SQLite internals and
virtual-table shadow tables. The JSON report includes schema names and
aggregate counts. An integrity failure or foreign-key violation returns
a failing exit code with the JSON report.

Phase 4 verification uses the same checks on the source and a disposable
copy. The inventory is a baseline for migration checks. Matching counts
alone does not establish row equivalence.
