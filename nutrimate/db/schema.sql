-- Phase 1 schema. Single user: no user_id anywhere, by design.
CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE target (
    id             INTEGER PRIMARY KEY,
    effective_from TEXT NOT NULL,            -- local date YYYY-MM-DD
    kcal           REAL NOT NULL,
    protein_g      REAL NOT NULL,
    carb_g         REAL NOT NULL,
    fat_g          REAL NOT NULL
);

CREATE TABLE food (
    id              INTEGER PRIMARY KEY,
    source          TEXT NOT NULL,           -- ifct | indb | usda | off | user | label | test
    source_ref      TEXT,
    name            TEXT NOT NULL,
    aliases         TEXT NOT NULL DEFAULT '',
    kcal_100g       REAL NOT NULL,
    protein_100g    REAL NOT NULL,
    carb_100g       REAL NOT NULL,
    fat_100g        REAL NOT NULL,
    fiber_100g      REAL,
    state_note      TEXT,                    -- e.g. raw / cooked
    dataset_version TEXT
);
CREATE VIRTUAL TABLE food_fts USING fts5(name, aliases, content='food', content_rowid='id');
CREATE TRIGGER food_ai AFTER INSERT ON food BEGIN
    INSERT INTO food_fts(rowid, name, aliases) VALUES (new.id, new.name, new.aliases);
END;
CREATE TRIGGER food_ad AFTER DELETE ON food BEGIN
    INSERT INTO food_fts(food_fts, rowid, name, aliases) VALUES ('delete', old.id, old.name, old.aliases);
END;

CREATE TABLE food_unit (
    food_id    INTEGER NOT NULL REFERENCES food(id) ON DELETE CASCADE,
    unit_name  TEXT NOT NULL,
    grams      REAL NOT NULL CHECK (grams > 0),
    confidence TEXT NOT NULL DEFAULT 'assumed',
    PRIMARY KEY (food_id, unit_name)
);

CREATE TABLE meal (
    id               INTEGER PRIMARY KEY,
    local_date       TEXT NOT NULL,
    slot             TEXT,                   -- breakfast | lunch | snack | dinner
    eaten_at_utc     TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'logged' CHECK (status IN ('logged','skipped')),
    note             TEXT,
    idempotency_key  TEXT NOT NULL UNIQUE,
    created_at_utc   TEXT NOT NULL
);
CREATE INDEX meal_date ON meal(local_date);

CREATE TABLE meal_item (
    id              INTEGER PRIMARY KEY,
    meal_id         INTEGER NOT NULL REFERENCES meal(id) ON DELETE CASCADE,
    food_id         INTEGER REFERENCES food(id),
    description_raw TEXT,
    quantity        REAL NOT NULL CHECK (quantity > 0),
    unit            TEXT NOT NULL,
    grams           REAL NOT NULL CHECK (grams > 0),
    kcal            REAL NOT NULL,           -- snapshot, written by code only
    protein_g       REAL NOT NULL,
    carb_g          REAL NOT NULL,
    fat_g           REAL NOT NULL,
    source_kind     TEXT NOT NULL CHECK (source_kind IN
                       ('label','db_exact','db_portion','recipe','llm_estimate')),
    assumptions     TEXT
);
CREATE INDEX meal_item_meal ON meal_item(meal_id);

CREATE TABLE change_log (
    id          INTEGER PRIMARY KEY,
    ts_utc      TEXT NOT NULL,
    entity      TEXT NOT NULL,
    entity_id   INTEGER NOT NULL,
    action      TEXT NOT NULL,
    before_json TEXT,
    after_json  TEXT
);
