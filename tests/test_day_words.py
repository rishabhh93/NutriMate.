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
])
def test_day_words_at_night_use_the_0400_day_start(word, expected):
    assert meals.resolve_day(word, AT_0152) == (expected, None)


@pytest.mark.parametrize("word", ["2025-12-30", "2025-12-31", "2027-01-01", "tomorrow", "someday", "45 days ago"])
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

