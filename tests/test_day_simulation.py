"""A whole day of reminders, the way production runs them: a cron tick every 5 minutes, each tick a
fresh database connection (like reminder_tick.py). Catches wrong times, duplicates and missing
summaries before they reach the phone.

Schedule (IST): lunch 15:00, snack 18:00, dinner 22:00 (follow-up 45 min later if unanswered),
summary 00:00 for the day that just ended. Breakfast is not asked.
"""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nutrimate import db, foods, meals, reminders

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parent.parent


def ticks(start, end, step=5):
    t = start
    while t < end:
        yield t
        t += timedelta(minutes=step)


def run_day(path, day=1, on_tick=None):
    """Tick from 04:00 on the given day to 04:00 the next; return [(HH:MM, kind, slot, text)]."""
    out = []
    for t in ticks(datetime(2026, 12, day, 4, 0, tzinfo=IST), datetime(2026, 12, day + 1, 4, 0, tzinfo=IST)):
        c = db.connect(path)                      # new connection per tick, like the cron script
        db.migrate(c)
        if on_tick:
            on_tick(c, t)
        for m in reminders.due_messages(c, t.astimezone(timezone.utc)):
            out.append((t.strftime("%H:%M"), m["kind"], m["slot"], m["text"]))
        c.close()
    return out


def kinds(events):
    return [(t, k, s) for t, k, s, _ in events]


def new_db(tmp_path):
    p = tmp_path / "n.db"
    c = db.connect(p); db.migrate(c); c.close()
    return p


def test_a_quiet_day_sends_exactly_the_scheduled_messages(tmp_path):
    ev = run_day(new_db(tmp_path))
    assert kinds(ev) == [
        ("15:00", "ask", "lunch"), ("15:45", "followup", "lunch"),
        ("18:00", "ask", "snack"), ("18:45", "followup", "snack"),
        ("22:00", "ask", "dinner"), ("22:45", "followup", "dinner"),
        ("00:00", "summary", "summary"),
    ]
    assert "2026-12-01" in ev[-1][3]                         # summary is for the day that ended
    assert all("Rishabh" in text for _, k, _, text in ev if k != "summary")


def test_logged_and_skipped_meals_are_not_chased(tmp_path):
    p = new_db(tmp_path)

    def act(c, t):
        if t.strftime("%H:%M") == "14:00":       # lunch logged before its reminder
            fid = foods.add_food(c, name="Roti", source="test", kcal_100g=297, protein_100g=9.8,
                                 carb_100g=51.5, fat_100g=7.4, units={"roti": 40})
            meals.log_meal(c, items=[{"food_id": fid, "quantity": 2, "unit": "roti"}],
                           slot="lunch", local_date="2026-12-01")
        if t.strftime("%H:%M") == "18:10":       # bare "skip" after the snack ask
            reminders.skip_meal(c, None, now_utc=t.astimezone(timezone.utc))

    ev = run_day(p, on_tick=act)
    assert kinds(ev) == [
        ("18:00", "ask", "snack"),
        ("22:00", "ask", "dinner"), ("22:45", "followup", "dinner"),
        ("00:00", "summary", "summary"),
    ]
    summary = ev[-1][3]
    assert "238 kcal" in summary and "lunch" in summary and "snack" not in summary.split("Not logged")[-1]


def test_two_days_in_a_row_each_get_their_own_messages(tmp_path):
    p = new_db(tmp_path)
    first, second = run_day(p, day=1), run_day(p, day=2)
    assert kinds(first) == kinds(second)
    assert "2026-12-02" in second[-1][3]


def test_running_the_same_day_twice_sends_nothing_new(tmp_path):
    """A restart or a second scheduler must never resend."""
    p = new_db(tmp_path)
    run_day(p)
    assert run_day(p) == []


def test_reminder_tick_script_runs(tmp_path):
    """The real cron script imports and exits cleanly (output depends on the real clock)."""
    env = {**os.environ, "NUTRIMATE_DB": str(tmp_path / "n.db"), "NUTRIMATE_HOME": str(ROOT)}
    r = subprocess.run([sys.executable, str(ROOT / "deploy/hermes/scripts/reminder_tick.py")],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
