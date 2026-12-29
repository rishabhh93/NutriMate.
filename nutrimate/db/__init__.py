"""SQLite access: connection and a tiny forward-only migration runner."""
import sqlite3
from importlib import resources
from pathlib import Path

# (target user_version, sql file). Append only; never edit an applied file.
MIGRATIONS = [
    (1, "schema.sql"),
    (2, "002_reminders.sql"),
    (3, "003_saved.sql"),
    (4, "004_new_schedule.sql"),
    (5, "005_food_quality.sql"),
]


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Apply any migrations newer than the database's user_version."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for target, filename in MIGRATIONS:
        if target <= version:
            continue
        sql = resources.files("nutrimate.db").joinpath(filename).read_text()
        conn.executescript(sql)
        conn.execute(f"PRAGMA user_version = {int(target)}")
        conn.commit()
        version = target
