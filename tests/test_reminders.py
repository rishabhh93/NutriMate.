"""Reminders use a fixed clock. IST = UTC+05:30, so 15:00 IST = 09:30 UTC.
Schedule: lunch 15:00, snack 18:00, dinner 22:00, summary 00:00 (breakfast is not asked)."""
from datetime import datetime, timedelta, timezone

import pytest

from nutrimate import db, meals, reminders

UTC = timezone.utc


def ist(h, m=0, day=1):
    """A UTC datetime for HH:MM IST on 2026-12-<day>."""
    return datetime(2026, 12, day, h, m, tzinfo=timezone(timedelta(hours=5, minutes=30))).astimezone(UTC)


def texts(msgs):
    return [m["kind"] + ":" + m["slot"] for m in msgs]


def test_nothing_before_the_scheduled_time(conn):
    assert reminders.due_messages(conn, ist(14, 59)) == []


def test_lunch_ask_is_sent_once_even_if_called_repeatedly(conn):
    assert texts(reminders.due_messages(conn, ist(15, 5))) == ["ask:lunch"]
    assert reminders.due_messages(conn, ist(15, 6)) == []
    assert reminders.due_messages(conn, ist(15, 30)) == []


def test_restart_does_not_resend(tmp_path):
    path = tmp_path / "n.db"
    c1 = db.connect(path); db.migrate(c1)
    assert texts(reminders.due_messages(c1, ist(15, 5))) == ["ask:lunch"]
    c1.close()                                          # "process restart"
    c2 = db.connect(path); db.migrate(c2)
    assert reminders.due_messages(c2, ist(15, 10)) == []


def test_catch_up_after_downtime_within_two_hours(conn):
    assert texts(reminders.due_messages(conn, ist(16, 30))) == ["ask:lunch"]   # 1.5 h late


def test_a_slot_missed_by_more_than_two_hours_is_dropped(conn):
    assert reminders.due_messages(conn, ist(17, 1)) == []                          # 2 h 1 min late
    assert reminders.due_messages(conn, ist(17, 30)) == []                         # and never later


def test_stale_followup_after_a_long_outage_is_not_sent(conn):
    reminders.due_messages(conn, ist(15, 5))
    assert reminders.due_messages(conn, ist(17, 30)) == []       # follow-up was due 15:50, now 1.5 h late


def test_no_ask_when_meal_already_logged(conn, food_ids):
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}],
                   slot="lunch", local_date="2026-12-01")
    assert reminders.due_messages(conn, ist(15, 5)) == []


def test_followup_once_after_45_minutes_if_still_unanswered(conn):
    reminders.due_messages(conn, ist(15, 5))
    assert reminders.due_messages(conn, ist(15, 40)) == []
    assert texts(reminders.due_messages(conn, ist(15, 51))) == ["followup:lunch"]
    assert reminders.due_messages(conn, ist(16, 30)) == []                          # only once


def test_no_followup_if_meal_logged_after_the_ask(conn, food_ids):
    reminders.due_messages(conn, ist(15, 5))
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}],
                   slot="lunch", local_date="2026-12-01")
    assert reminders.due_messages(conn, ist(15, 55)) == []


def test_skip_stops_the_followup_and_is_idempotent(conn):
    reminders.due_messages(conn, ist(15, 5))
    reminders.skip_meal(conn, "lunch", "2026-12-01", ist(15, 10))
    reminders.skip_meal(conn, "lunch", "2026-12-01", ist(15, 11))
    assert conn.execute("SELECT COUNT(*) FROM meal WHERE status='skipped'").fetchone()[0] == 1
    assert reminders.due_messages(conn, ist(15, 55)) == []


def test_skip_accepts_plural_and_case(conn):
    assert reminders.skip_meal(conn, "Snacks", "2026-12-01")["skipped"] == "snack"


def test_skip_rejects_unknown_slot(conn):
    import pytest
    with pytest.raises(ValueError):
        reminders.skip_meal(conn, "brunch", "2026-12-01")


def test_summary_at_midnight_counts_the_day_that_just_ended(conn, food_ids):
    meals.log_meal(conn, items=[{"food_id": food_ids["roti"], "quantity": 3, "unit": "roti"}],
                   slot="lunch", local_date="2026-12-01")
    assert not any(m["kind"] == "summary" for m in reminders.due_messages(conn, ist(23, 50)))
    msgs = reminders.due_messages(conn, ist(0, 5, day=2))        # 00:05 on the 2nd
    summary = [m for m in msgs if m["kind"] == "summary"]
    assert len(summary) == 1 and "2026-12-01" in summary[0]["text"]
    assert "356 kcal" in summary[0]["text"]
    assert not any(m["kind"] == "summary" for m in reminders.due_messages(conn, ist(0, 20, day=2)))


def test_summary_does_not_list_breakfast_as_missing(conn):
    msgs = reminders.due_messages(conn, ist(0, 5, day=2))
    text = [m for m in msgs if m["kind"] == "summary"][0]["text"]
    assert "breakfast" not in text


def test_new_schedule_times_and_breakfast_off(conn):
    rows = {r["name"]: (r["local_time"], r["enabled"]) for r in conn.execute("SELECT * FROM reminder_slot")}
    assert rows == {"breakfast": ("09:00", 0), "lunch": ("15:00", 1), "snack": ("18:00", 1),
                    "dinner": ("22:00", 1), "summary": ("00:00", 1)}
    assert reminders.due_messages(conn, ist(9, 5)) == []         # no breakfast ask


def test_pending_prompt_points_at_the_open_question_then_clears(conn, food_ids):
    assert reminders.pending_prompt(conn, ist(14, 55)) is None
    reminders.due_messages(conn, ist(15, 5))
    p = reminders.pending_prompt(conn, ist(15, 6))
    assert p and p["slot"] == "lunch"
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"}],
                   slot="lunch", local_date="2026-12-01")
    assert reminders.pending_prompt(conn, ist(15, 7)) is None
    assert reminders.pending_prompt(conn, ist(23, 0)) is None     # stale question expires


def test_skip_with_no_slot_skips_the_meal_last_asked_about(conn):
    reminders.due_messages(conn, ist(15, 5))                      # lunch ask goes out
    out = reminders.skip_meal(conn, None, now_utc=ist(15, 20))
    assert out == {"skipped": "lunch", "local_date": "2026-12-01"}
    assert reminders.due_messages(conn, ist(15, 50)) == []        # no follow-up after the skip
    assert conn.execute("SELECT slot FROM meal WHERE status='skipped'").fetchall()[0][0] == "lunch"


def test_skip_with_no_slot_picks_the_latest_ask_not_an_older_one(conn):
    reminders.due_messages(conn, ist(15, 5))                      # lunch, never answered
    reminders.due_messages(conn, ist(18, 5))                     # snack asked later
    assert reminders.skip_meal(conn, "", now_utc=ist(18, 10))["skipped"] == "snack"


def test_skip_with_no_slot_and_nothing_pending_is_an_error(conn):
    with pytest.raises(ValueError):
        reminders.skip_meal(conn, None, now_utc=ist(17, 0))


def test_reminder_day_matches_meal_day_between_midnight_and_four(conn):
    # 03:30 IST on the 2nd still belongs to the 1st; the summary was due at 00:00 but 3.5 h late: dropped
    assert reminders.due_messages(conn, ist(3, 30, day=2)) == []
    # and the first reminder after 04:00 is for the new day
    assert reminders.due_messages(conn, ist(15, 5, day=2))[0]["slot"] == "lunch"
    assert conn.execute("SELECT local_date FROM reminder_event").fetchone()[0] == "2026-12-02"
