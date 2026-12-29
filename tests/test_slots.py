"""The server picks the meal: a meal word the user typed, else a waiting reminder, else the
user's own reminder times. The chat model can never pick one from the food (poha != breakfast)."""
import pytest

from nutrimate import meals, reminders, saved, tools
from test_reminders import ist


@pytest.fixture
def clock(monkeypatch):
    def set_to(dt):
        monkeypatch.setattr(meals, "now_utc", lambda: dt)
    return set_to


def log(conn, food_ids, **kw):
    return tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}], **kw)


def test_no_meal_word_at_2am_is_dinner(conn, food_ids, clock):
    clock(ist(2, 0, day=2))                    # 02:00 on Dec 2 still counts as Dec 1
    r = log(conn, food_ids)
    assert (r["slot"], r["local_date"]) == ("dinner", "2026-12-01")


def test_no_meal_word_follows_reminder_times(conn, food_ids, clock):
    clock(ist(12, 30))
    assert log(conn, food_ids)["slot"] == "lunch"          # standard hours said lunch too
    clock(ist(16, 15))
    assert log(conn, food_ids)["slot"] == "lunch"          # standard hours said snack


def test_answering_a_reminder_uses_its_meal(conn, food_ids, clock):
    reminders.due_messages(conn, ist(15, 0))               # lunch ask goes out at 15:00
    clock(ist(17, 0))                                      # by the clock alone this is snack
    assert log(conn, food_ids)["slot"] == "lunch"


def test_a_meal_word_the_user_typed_wins(conn, food_ids, clock):
    reminders.due_messages(conn, ist(15, 0))
    clock(ist(15, 10))
    assert log(conn, food_ids, meal_word="breakfast")["slot"] == "breakfast"
    assert log(conn, food_ids, meal_word="raat ka khana")["slot"] == "dinner"


def test_a_word_that_is_not_a_meal_asks_instead_of_guessing(conn, food_ids, clock):
    clock(ist(15, 10))
    r = log(conn, food_ids, meal_word="poha")
    assert "error" in r and "which meal" in r["error"]
    assert conn.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 0


def test_saved_meal_also_uses_the_server_rule(conn, food_ids, clock):
    clock(ist(2, 0, day=2))
    saved.save_meal(conn, "usual eggs", [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}])
    r = tools.log_saved_meal(conn, "usual eggs", local_date="2026-12-01")
    assert r["slot"] == "dinner"
