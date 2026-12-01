"""Rehearse the SQLx episode index against a disposable SQLite online backup."""

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from time import perf_counter


def row_digest(row):
    """Create a typed digest so SQLite integers and floats stay distinct."""
    payload = json.dumps(
        [(type(value).__name__, value.hex() if isinstance(value, (bytes, float)) else value)
         for value in row],
        ensure_ascii=True, separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("ascii")).digest()


def inspect(path, legacy_tables=None):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        schema = dict(db.execute("SELECT name, sql FROM main.sqlite_schema"))
        if legacy_tables is None:
            legacy_tables = tuple(
                name for (name,) in db.execute(
                    "SELECT name FROM pragma_table_list WHERE schema = 'main' "
                    "AND type IN ('table', 'virtual', 'shadow') AND name <> 'sqlite_schema'"
                )
            )
        tables = {}
        for name in legacy_tables:
            identifier = '"' + name.replace('"', '""') + '"'
            tables[name] = Counter(row_digest(row) for row in db.execute(f"SELECT * FROM main.{identifier}"))
        healthy = (
            db.execute("PRAGMA main.integrity_check(1)").fetchone() == ("ok",)
            and db.execute("PRAGMA main.foreign_key_check").fetchone() is None
        )
        version = db.execute("PRAGMA main.user_version").fetchone()[0]
    return schema, tables, healthy, version


def rehearse(source, binary):
    with tempfile.TemporaryDirectory(prefix="yuna-memory-rehearsal-") as directory:
        copy = Path(directory) / "copy.db"
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin,
            closing(sqlite3.connect(copy)) as destination,
        ):
            origin.execute("PRAGMA query_only=ON")
            origin.backup(destination)

        schema, rows, healthy, version = inspect(copy)
        if not healthy:
            raise RuntimeError("SQLite backup failed its integrity checks")
        timings = []
        for _ in range(2):
            start = perf_counter()
            subprocess.run([binary, copy], check=True, timeout=120)
            timings.append(round((perf_counter() - start) * 1000, 2))
            after_schema, after_rows, after_healthy, after_version = inspect(copy, tuple(rows))
            if (not after_healthy or version != after_version or rows != after_rows
                    or any(name not in after_schema or after_schema[name] != ddl
                           for name, ddl in schema.items())):
                raise RuntimeError("Migration changed legacy schema, row contents or health")

        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as db:
            applied = db.execute("SELECT version, success FROM _sqlx_migrations").fetchall()
            if applied != [(1, 1)]:
                raise RuntimeError("Unexpected migration ledger")

    return {
        "legacy_tables_verified": len(rows),
        "legacy_rows_verified": sum(sum(values.values()) for values in rows.values()),
        "legacy_schema_objects_verified": len(schema),
        "migration_ms": timings[0],
        "repeat_ms": timings[1],
        "user_version_preserved": True,
        "idempotent": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("rust_migration_binary", type=Path)
    args = parser.parse_args()
    report = rehearse(args.source.resolve(strict=True), args.rust_migration_binary.resolve(strict=True))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
