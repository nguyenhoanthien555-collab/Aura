CREATE TABLE proactive_send_history (
    id INTEGER PRIMARY KEY,
    schedule TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL
);

CREATE INDEX proactive_send_history_recent ON proactive_send_history(schedule, id DESC);

PRAGMA user_version = 3;
