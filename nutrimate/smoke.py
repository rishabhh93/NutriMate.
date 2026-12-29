"""Post-deploy checks on the LIVE database, read-only: the tool round-trip runs on a copy.

  python -m nutrimate.smoke            (inside the container; deploy/smoke.sh calls it)
Prints PASS/FAIL per check; exit code 1 if anything failed.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

from . import db, tools

EXPECTED_SLOTS = {"breakfast": ("09:00", 0), "lunch": ("15:00", 1), "snack": ("18:00", 1),
                  "dinner": ("22:00", 1), "summary": ("00:00", 1)}


def run(path: str, expected_slots: dict | None = EXPECTED_SLOTS) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    ok = lambda cond, msg: out.append((bool(cond), msg))
    live = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    live.row_factory = sqlite3.Row
    version = live.execute("PRAGMA user_version").fetchone()[0]
    latest = db.MIGRATIONS[-1][0]
    ok(version == latest, f"schema version {version} (latest {latest})")
    slots = {r["name"]: (r["local_time"], r["enabled"]) for r in live.execute("SELECT * FROM reminder_slot")}
    if expected_slots is not None:
        ok(slots == expected_slots, f"reminder slots {slots}")
    counts = dict(live.execute("SELECT source, COUNT(*) FROM food GROUP BY source").fetchall())
    for src in ("indb", "usda", "chatgpt_est"):
        ok(counts.get(src, 0) > 0, f"{src} foods: {counts.get(src, 0)}")
    ok("test" not in counts, f"no demo foods (test: {counts.get('test', 0)})")
    ok(counts.get("usda", 0) < 100, f"USDA rows look sane ({counts.get('usda', 0)})")
    q = dict(live.execute("SELECT coalesce(quality, 'none'), COUNT(*) FROM food WHERE source='indb' "
                          "GROUP BY 1").fetchall())
    ok(q.get("unverified", 0) + q.get("implausible", 0) == 0,
       f"INDB dishes corrected: {q.get('chatgpt', 0)}, unverified: {q.get('unverified', 0)}, "
       f"wrong in source: {q.get('implausible', 0)}")

    # tool round-trip on a copy, so the real history is never touched
    with tempfile.TemporaryDirectory() as t:
        copy = db.connect(os.path.join(t, "copy.db"))
        live.backup(copy)
        hits = tools.search_foods(copy, "eggs")["results"]
        egg = next((h for h in hits if "egg" in h["name"].lower() and "mayonnaise" not in h["name"].lower()), None)
        ok(egg, f"search 'eggs' -> {hits[0]['name'] if hits else 'nothing'}")
        if egg:
            r = tools.log_meal(copy, [{"food_id": egg["id"], "quantity": 100, "unit": "g"}],
                               slot="snack", local_date="2000-01-01")
            ok("error" not in r and r["totals"]["kcal"] > 0, f"log_meal on a copy: {r.get('totals', r)}")
            ok("logged:" in r.get("reply_text", ""), "log_meal returns the friendly reply_text")
            s = tools.get_day_summary(copy, "2000-01-01")
            ok(s["totals"]["kcal"] == r["totals"]["kcal"], "day summary reads the meal back")
        copy.close()
    live.close()
    return out


def main() -> int:
    results = run(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    for good, msg in results:
        print(("PASS  " if good else "FAIL  ") + msg)
    return 0 if all(g for g, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
