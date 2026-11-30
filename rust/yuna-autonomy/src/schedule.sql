CREATE TABLE proactive_schedule (
    name TEXT PRIMARY KEY,
    cadence_ms INTEGER NOT NULL CHECK (cadence_ms > 0),
    scheduled_for INTEGER NOT NULL,
    available_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    lease_started_at INTEGER,
    lease_until INTEGER
);

CREATE INDEX proactive_schedule_due ON proactive_schedule(available_at, name);

PRAGMA user_version = 2;
