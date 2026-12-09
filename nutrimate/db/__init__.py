"""SQLite access: connection and a tiny forward-only migration runner."""
import sqlite3
from importlib import resources
from pathlib import Path


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Apply schema.sql once. Later phases add numbered files here."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= 1:
        return
    sql = resources.files("nutrimate.db").joinpath("schema.sql").read_text()
    conn.executescript(sql)
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
