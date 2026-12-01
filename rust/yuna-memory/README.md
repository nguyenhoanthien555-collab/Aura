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

## Rehearse the episodic index

```powershell
cargo build --locked -p yuna-memory --example migrate_episode_index
python -m scripts.verify_rust_memory_migration data/memory.db target/debug/examples/migrate_episode_index.exe
```

The verifier takes an online SQLite backup into an isolated temporary
directory, runs the migration twice, and compares legacy schema and
typed row digests after each run. The database source is opened read-only.
The verification summary contains only aggregate counts and timing.

Migration 1 requires the existing `episodic_memories` table. It adds an
external-content FTS5 index and sync triggers in one SQLx migration. SQLite
stores the original episode content in its existing table, and the migration
records its version and checksum in `_sqlx_migrations`. Existing Python
writers continue using their normal inserts, updates and deletes. Run
the example only against a disposable copy, as in the verifier above.

The Rust search returns episode provenance with a bounded BM25 result
set. It quotes query terms and binds the query and category parameters.
The lexical index is a preview for the hybrid retrieval migration.

## Read existing transcripts

`LegacyTranscript` follows the existing Python `MemoryManager.get_recent`
ordering and exact session filter. It opens the SQLite file read-only
and returns at most 128 rows. Databases written before session IDs
exist expose their legacy rows only to the default session. Timestamps
and roles are carried through unmodified.

`TranscriptWriter` is the native write primitive for completed turns.
It requires an existing `messages` table with session IDs. It uses the
existing columns and Python's local timestamp format, with one SQLite
statement for the user and assistant rows. The standalone native
transport can use it with an explicit SQLite setting. The Python
repository continues to own writes for FastAPI and desktop callers.

## Preview hybrid retrieval

`yuna_memory::hybrid::search` combines the BM25 ranking and the existing
`semantic_vectors` table using weighted reciprocal rank fusion in one
read transaction. The caller supplies a query vector and its embedding
provider, model and version. Cosine search only compares compatible
float32 vectors joined to live episodes. It fetches the text and provenance
of ranked semantic hits after scoring, reusing the lexical rows already
loaded from the same snapshot. If no compatible query vector
is available, lexical ranking still works. Category and optional date
scope apply to both paths. A future-dated event is visible only when
its category is a plan. Results retain existing episode provenance,
and confidence, importance and recency break fusion ties.

Run the release-mode fixture benchmark to measure SQLite retrieval
without embedding generation, provider HTTP calls or prompt assembly.

```powershell
cargo test --release --locked -p yuna-memory --test hybrid benchmark_hybrid_snapshot -- --ignored --nocapture
cargo test --release --locked -p yuna-memory --test hybrid benchmark_hybrid_long_episodes -- --ignored --nocapture
```

## Use the hybrid reader in the existing Memory pipeline

Install the optional Maturin wheel and use a migrated SQLite copy with
the existing Memory configuration.

```yaml
memory:
  recall: true
  native_hybrid: true
  semantic:
    enabled: true
    provider: hashing
```

The Python pipeline opens the database already bound to its SQLAlchemy
session using a two-connection, read-only SQLx pool. The native path
uses the configured retrieval scope and existing embedding provider.
The Python tokenizer supplies the same meaningful query terms to FTS5.
Python still owns memory writes, embedding policy and prompt rendering.
An absent wheel or index leaves the current Python retriever active.
An unavailable embedding uses FTS5 alone. An SQLx query failure uses
the existing Python lexical ranker for that query.
