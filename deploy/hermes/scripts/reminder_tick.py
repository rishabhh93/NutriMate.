"""Hermes no-agent cron script: prints any due check-in messages (empty output = stay silent)."""
import os
import sys

sys.path.insert(0, os.environ.get("NUTRIMATE_HOME", "/app"))

from nutrimate import db, meals, reminders  # noqa: E402

conn = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
db.migrate(conn)
msgs = reminders.due_messages(conn, meals.now_utc())
if msgs:
    print("\n\n".join(m["text"] for m in msgs))
