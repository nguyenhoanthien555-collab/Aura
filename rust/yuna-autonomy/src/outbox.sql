CREATE TABLE notifications (
    notification_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    device_id TEXT NOT NULL,
    message TEXT NOT NULL,
    reason TEXT NOT NULL,
    priority TEXT NOT NULL,
    source TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
    retain_until INTEGER NOT NULL CHECK (retain_until >= expires_at),
    lease_token TEXT,
    lease_device TEXT,
    lease_until INTEGER,
    delivered_at INTEGER
);

CREATE INDEX notifications_recipient_created
    ON notifications(device_id, created_at, notification_id)
    WHERE delivered_at IS NULL;
CREATE INDEX notifications_retention ON notifications(retain_until);

PRAGMA application_id = 1498762831;
PRAGMA user_version = 1;
