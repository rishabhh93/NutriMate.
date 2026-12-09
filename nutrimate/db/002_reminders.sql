-- Reminder slots (times are local Asia/Kolkata wall-clock, HH:MM) and the exactly-once event log.
CREATE TABLE reminder_slot (
    name               TEXT PRIMARY KEY,         -- breakfast | lunch | snack | dinner | summary
    local_time         TEXT NOT NULL,            -- HH:MM
    followup_after_min INTEGER,                  -- NULL = no follow-up
    enabled            INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE reminder_event (
    id                   INTEGER PRIMARY KEY,
    local_date           TEXT NOT NULL,
    slot                 TEXT NOT NULL REFERENCES reminder_slot(name),
    state                TEXT NOT NULL CHECK (state IN ('sent','followed_up','answered')),
    sent_at_utc          TEXT NOT NULL,
    followup_sent_at_utc TEXT,
    UNIQUE (local_date, slot)                    -- the exactly-once guard
);

INSERT INTO reminder_slot(name, local_time, followup_after_min) VALUES
    ('breakfast', '09:00', 45),
    ('lunch',     '14:00', 45),
    ('snack',     '17:00', 45),
    ('dinner',    '21:00', 45),
    ('summary',   '22:00', NULL);
