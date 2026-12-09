-- "My usual breakfast": named, reusable meals. Remembering a meal never means it was eaten:
-- logging one is always an explicit act (log_saved_meal).
CREATE TABLE saved_meal (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    aliases TEXT NOT NULL DEFAULT ''             -- comma-separated alternative names
);

CREATE TABLE saved_meal_item (
    id            INTEGER PRIMARY KEY,
    saved_meal_id INTEGER NOT NULL REFERENCES saved_meal(id) ON DELETE CASCADE,
    food_id       INTEGER NOT NULL REFERENCES food(id),
    quantity      REAL NOT NULL CHECK (quantity > 0),
    unit          TEXT NOT NULL
);
CREATE INDEX saved_meal_item_meal ON saved_meal_item(saved_meal_id);
