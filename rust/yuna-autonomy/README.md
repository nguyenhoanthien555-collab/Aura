# Yuna autonomy outbox

The SQLx outbox preview stores notifications in a dedicated SQLite
database. Keep the existing proactive policy responsible for deciding
when to contact the owner. Store the resulting decision with a stable
idempotency key and a delivery expiry.

1. `enqueue` assigns a notification ID. Replaying the same key and
   payload returns that ID and preserves the original delivery window.
2. `claim` leases a capped batch to a device. One worker can claim a
   given row at a time. An unacknowledged row can be reclaimed after
   its lease expires, with the same ID and a fresh lease token.
3. `acknowledge` accepts the current device's lease. Retry the same
   acknowledgement after a lost response. Consumers can deduplicate
   retry delivery by notification ID.
4. `prune_expired` clears records after the delivery window and an
   additional 24-hour deduplication window.

The claim and acknowledgement calls use caller-provided Unix
milliseconds so a service can consistently use its own clock. A
broadcast goes to the first eligible claimant, matching the current
poll contract. Authentication and scheduler wiring belong to the
calling service. In-memory FastAPI notification polling remains the
production API while the durable path is tested locally.

```powershell
cargo test --locked -p yuna-autonomy
```

Run the fixture benchmark to measure enqueue, claim and acknowledge
together against a temporary SQLite file.

```powershell
cargo test --locked --release -p yuna-autonomy --test outbox benchmark_durable_round_trip -- --ignored --nocapture
```
