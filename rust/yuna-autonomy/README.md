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
broadcast goes to the first eligible claimant. FastAPI authenticates
all collection and acknowledgement requests using its existing bearer token.

```powershell
cargo test --locked -p yuna-autonomy
```

Run the fixture benchmark to measure enqueue, claim and acknowledge
together against a temporary SQLite file.

```powershell
cargo test --locked --release -p yuna-autonomy --test outbox benchmark_durable_round_trip -- --ignored --nocapture
```

## Periodic proactive ticks

The same database persists each schedule and its current lease. Register
a cadence with `proactive_schedule().register`, then use `claim_due` to
lease one due policy tick. A worker with an expired lease can no longer
complete that tick. On success, `complete` advances the schedule and,
if policy produced a notification, commits both changes in one SQLite
transaction. Retry uses backoff and skips a tick after three reported
failures. After downtime, one overdue evaluation runs and the next tick
uses the current time to set its deadline.

Version 2 adds the schedule table and index to the existing dedicated
outbox database. Version 3 adds a bounded send history for transactional
delivery. The server policy and Android transport use their existing
entry points.

## Use the durable schedule with FastAPI

Build and install the optional Maturin wheel for `yuna-autonomy`.
Then configure the existing daemon with a dedicated SQLite path.
A relative path is resolved under the server data directory.

```yaml
server:
  daemon:
    enabled: true
    proactive_schedule_db: proactive-schedule.db
```

The daemon uses the persisted deadline and lease before evaluating
the existing `ProactiveEngine` policy. The configured proactive interval,
quiet hours, cooldowns and send ledger remain authoritative. A missing
or unavailable wheel leaves the existing daemon cadence active.

## Use the durable outbox with FastAPI and Android

With the same wheel installed, set a dedicated outbox path under
`server`. Relative paths resolve under the server data directory.

```yaml
server:
  notification_outbox_db: companion-notifications.db
```

FastAPI subscribes the SQLx store to the existing notification event.
Updated Android apps call `POST /api/notifications/claim`, post each
notification to Android, then call `POST /api/notifications/acknowledge`.
A claim reserves the row for 60 seconds and returns its ID and lease
token. After a lost response or app restart, a later claim can recover
the same ID under a new lease, until the 30-minute delivery window ends.
An acknowledgement can be retried with the same lease token. The
daemon's existing pruning interval governs retention cleanup.

The original GET remains available for older clients and consumes its
batch from the same store in one statement. This endpoint keeps its
one-shot semantics. Without the setting or wheel, the server uses the
existing in-memory queue and the updated Android client falls back to GET.
Android updates an active notification with the same ID and suppresses
a second alert. A dismissal before the server receives acknowledgement
can allow a later retry to display it again.

## Commit scheduler delivery and cooldown history together

Point both options to the same dedicated local SQLx database.

```yaml
server:
  notification_outbox_db: proactive.db
  daemon:
    enabled: true
    proactive_schedule_db: proactive.db
```

The existing policy evaluates each scheduled tick. A send advances
the schedule, inserts the notification and records recent policy
history in one fenced transaction. On restart the next leased tick
merges the latest committed sends into the policy's existing history,
including any older JSON ledger entries. Device polling can collect the
same committed record even if the server stopped before Python observed
the commit. The independent paths remain available with separate files.

## Simulated daily routine

The autonomy wheel can also persist an optional fictional routine in a
dedicated file. A relative path resolves under the server data directory.

```yaml
server:
  daemon:
    enabled: true
    simulated_routine_db: simulated-routine.db
```

The daemon uses the existing configured local clock. From 08:00 until
18:00 it can record one step per observed day toward a three-step
fictional writing goal. The journal and quiet hours follow at
18:00 and 22:00. A stopped daemon skips the unobserved windows.
The goal, last observed phase and at most 30 observed days survive
restart. The authenticated `GET /api/system/simulated-state` returns
the snapshot with `simulated: true`. This routine writes only to its
dedicated SQLite file and runs without invoking providers or tools.
