"""The server, not the model, turns the user's day words into dates (Dec 31 bug: the model guessed 2025)."""
from datetime import datetime, timedelta, timezone

import pytest

from nutrimate import meals, tools

IST = timezone(timedelta(hours=5, minutes=30))
AT_0152 = datetime(2026, 12, 31, 1, 52, tzinfo=IST)     # NutriMate day is still Dec 30 (04:00 start)


@pytest.mark.parametrize("word,expected", [
    ("", "2026-12-30"), ("today", "2026-12-30"), ("aaj", "2026-12-30"),
    ("yesterday", "2026-12-29"), ("Kal", "2026-12-29"),
    ("day before yesterday", "2026-12-28"), ("parso", "2026-12-28"),
    ("3 days ago", "2026-12-27"), ("1 day ago", "2026-12-29"),
    ("wednesday", "2026-12-30"), ("last wednesday", "2026-12-23"), ("monday", "2026-12-28"),
    ("2026-12-29", "2026-12-29"),
    # how he really types it
    ("the day before yesterday", "2026-12-28"), ("yesterday night", "2026-12-29"), ("kal raat", "2026-12-29"),
    ("Yesterday!", "2026-12-29"), ("two days ago", "2026-12-28"), ("2 days back", "2026-12-28"),
    ("on monday", "2026-12-28"), ("this morning", "2026-12-30"), ("tonight", "2026-12-30"),
    ("last night", "2026-12-30"),     # 01:52: last night's dinner is still this NutriMate day
])
def test_day_words_at_night_use_the_0400_day_start(word, expected):
    assert meals.resolve_day(word, AT_0152) == (expected, None)


AT_1000 = datetime(2026, 12, 31, 10, 0, tzinfo=IST)


@pytest.mark.parametrize("word,expected", [
    ("today", "2026-12-31"), ("yesterday night", "2026-12-30"), ("last night", "2026-12-30"),
    ("this morning", "2026-12-31"), ("the day before yesterday", "2026-12-29"),
])
def test_day_words_in_the_morning(word, expected):
    assert meals.resolve_day(word, AT_1000) == (expected, None)


@pytest.mark.parametrize("word", ["last", "night", "2025-12-30", "2025-12-31", "2027-01-01", "tomorrow", "someday", "45 days ago"])
def test_wrong_year_future_and_unknown_days_are_refused(word):
    d, err = meals.resolve_day(word, AT_0152)
    assert d is None and err


@pytest.fixture
def at_0152(monkeypatch):
    monkeypatch.setattr(meals, "now_utc", lambda: AT_0152.astimezone(timezone.utc))


def test_log_yesterday_lands_on_yesterday(conn, food_ids, at_0152):
    out = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 100, "unit": "g"}],
                         meal_word="dinner", day="yesterday")
    assert out["local_date"] == "2026-12-29"
    assert tools.get_day_summary(conn, day="yesterday")["totals"]["kcal"] > 0
    assert tools.get_day_summary(conn)["totals"]["kcal"] == 0


def test_model_guessed_year_is_refused_not_saved(conn, food_ids, at_0152):
    out = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 100, "unit": "g"}],
                         day="2025-12-30")
    assert "error" in out
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0
    assert "error" in tools.get_day_summary(conn, day="2025-12-30")
    assert "error" in tools.skip_meal(conn, "lunch", day="2025-12-30")



def test_past_day_without_a_meal_asks_and_leaves_todays_reminder(conn, food_ids, at_0152):
    from nutrimate import reminders
    now = AT_0152.astimezone(timezone.utc)
    conn.execute("INSERT INTO reminder_event(local_date, slot, state, sent_at_utc) VALUES (?,?,?,?)",
                 ("2026-12-30", "dinner", "sent", now.isoformat()))
    egg = [{"food_id": food_ids["egg"], "quantity": 100, "unit": "g"}]
    out = tools.log_meal(conn, egg, day="yesterday")
    assert "which meal" in out["error"]
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0
    assert reminders.pending_prompt(conn, now)["slot"] == "dinner"      # still waiting for today
    assert "which meal" in tools.skip_meal(conn, day="yesterday")["error"]
    assert "which meal" in tools.log_saved_meal(conn, "anything", day="kal raat")["error"]
    # today's words and a named meal still work
    assert tools.log_meal(conn, egg, meal_word="lunch", day="yesterday")["slot"] == "lunch"
    assert tools.log_meal(conn, egg, day="today")["local_date"] == "2026-12-30"
