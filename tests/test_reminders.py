"""Reminders use a fixed clock. IST = UTC+05:30, so 09:00 IST = 03:30 UTC."""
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
    assert reminders.due_messages(conn, ist(8, 59)) == []


def test_breakfast_ask_is_sent_once_even_if_called_repeatedly(conn):
    assert texts(reminders.due_messages(conn, ist(9, 5))) == ["ask:breakfast"]
    assert reminders.due_messages(conn, ist(9, 6)) == []
    assert reminders.due_messages(conn, ist(9, 30)) == []


def test_restart_does_not_resend(tmp_path):
    path = tmp_path / "n.db"
    c1 = db.connect(path); db.migrate(c1)
    assert texts(reminders.due_messages(c1, ist(9, 5))) == ["ask:breakfast"]
    c1.close()                                          # "process restart"
    c2 = db.connect(path); db.migrate(c2)
    assert reminders.due_messages(c2, ist(9, 10)) == []


def test_catch_up_after_downtime_within_two_hours(conn):
    assert texts(reminders.due_messages(conn, ist(10, 30))) == ["ask:breakfast"]   # 1.5 h late


def test_a_slot_missed_by_more_than_two_hours_is_dropped(conn):
    assert reminders.due_messages(conn, ist(11, 1)) == []                          # 2 h 1 min late
    assert reminders.due_messages(conn, ist(11, 30)) == []                         # and never later


def test_stale_followup_after_a_long_outage_is_not_sent(conn):
    reminders.due_messages(conn, ist(9, 5))
    assert reminders.due_messages(conn, ist(13, 0)) == []        # follow-up was due 9:50, now 3 h late


def test_no_ask_when_meal_already_logged(conn, food_ids):
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}],
                   slot="breakfast", local_date="2026-12-01")
    assert reminders.due_messages(conn, ist(9, 5)) == []


def test_followup_once_after_45_minutes_if_still_unanswered(conn):
    reminders.due_messages(conn, ist(9, 5))
    assert reminders.due_messages(conn, ist(9, 40)) == []
    assert texts(reminders.due_messages(conn, ist(9, 51))) == ["followup:breakfast"]
    assert reminders.due_messages(conn, ist(10, 30)) == []                          # only once


def test_no_followup_if_meal_logged_after_the_ask(conn, food_ids):
    reminders.due_messages(conn, ist(9, 5))
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}],
                   slot="breakfast", local_date="2026-12-01")
    assert reminders.due_messages(conn, ist(9, 55)) == []


def test_skip_stops_the_followup_and_is_idempotent(conn):
    reminders.due_messages(conn, ist(9, 5))
    reminders.skip_meal(conn, "breakfast", "2026-12-01", ist(9, 10))
    reminders.skip_meal(conn, "breakfast", "2026-12-01", ist(9, 11))
    assert conn.execute("SELECT COUNT(*) FROM meal WHERE status='skipped'").fetchone()[0] == 1
    assert reminders.due_messages(conn, ist(9, 55)) == []


def test_skip_accepts_plural_and_case(conn):
    assert reminders.skip_meal(conn, "Snacks", "2026-12-01")["skipped"] == "snack"


def test_skip_rejects_unknown_slot(conn):
    import pytest
    with pytest.raises(ValueError):
        reminders.skip_meal(conn, "brunch", "2026-12-01")


def test_summary_at_ten_pm_uses_stored_records(conn, food_ids):
    meals.log_meal(conn, items=[{"food_id": food_ids["roti"], "quantity": 3, "unit": "roti"}],
                   slot="lunch", local_date="2026-12-01")
    msgs = reminders.due_messages(conn, ist(22, 5))
    summary = [m for m in msgs if m["kind"] == "summary"]
    assert len(summary) == 1 and "Summary for 2026-12-01" in summary[0]["text"]
    assert "356 kcal" in summary[0]["text"]
    assert not any(m["kind"] == "summary" for m in reminders.due_messages(conn, ist(22, 20)))


def test_pending_prompt_points_at_the_open_question_then_clears(conn, food_ids):
    assert reminders.pending_prompt(conn, ist(9, 1)) is None
    reminders.due_messages(conn, ist(9, 5))
    p = reminders.pending_prompt(conn, ist(9, 6))
    assert p and p["slot"] == "breakfast"
    meals.log_meal(conn, items=[{"food_id": food_ids["egg"], "quantity": 1, "unit": "egg"}],
                   slot="breakfast", local_date="2026-12-01")
    assert reminders.pending_prompt(conn, ist(9, 7)) is None
    assert reminders.pending_prompt(conn, ist(16, 0)) is None     # stale question expires


def test_skip_with_no_slot_skips_the_meal_last_asked_about(conn):
    reminders.due_messages(conn, ist(9, 5))                      # breakfast ask goes out
    out = reminders.skip_meal(conn, None, now_utc=ist(9, 20))
    assert out == {"skipped": "breakfast", "local_date": "2026-12-01"}
    assert reminders.due_messages(conn, ist(9, 50)) == []        # no follow-up after the skip
    assert conn.execute("SELECT slot FROM meal WHERE status='skipped'").fetchall()[0][0] == "breakfast"


def test_skip_with_no_slot_picks_the_latest_ask_not_an_older_one(conn):
    reminders.due_messages(conn, ist(9, 5))                      # breakfast, never answered
    reminders.due_messages(conn, ist(14, 5))                     # lunch asked later
    assert reminders.skip_meal(conn, "", now_utc=ist(14, 10))["skipped"] == "lunch"


def test_skip_with_no_slot_and_nothing_pending_is_an_error(conn):
    with pytest.raises(ValueError):
        reminders.skip_meal(conn, None, now_utc=ist(11, 0))


def test_reminder_day_matches_meal_day_between_midnight_and_four(conn):
    # 03:30 IST on the 2nd still belongs to the 1st; its 09:00 / 14:00 slots are long past, nothing is due
    assert reminders.due_messages(conn, ist(3, 30, day=2)) == []
    # and the first reminder after 04:00 is for the new day
    assert reminders.due_messages(conn, ist(9, 5, day=2))[0]["slot"] == "breakfast"
    assert conn.execute("SELECT local_date FROM reminder_event").fetchone()[0] == "2026-12-02"
