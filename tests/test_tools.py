"""The LLM-facing layer must return errors as data (so the agent can ask the user), never raise."""
from nutrimate import tools


def test_search_then_log_returns_computed_numbers(conn, food_ids):
    found = tools.search_foods(conn, "egg")["results"]
    assert found and found[0]["units"]["egg"] == 50
    out = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}],
                         slot="breakfast", local_date="2026-12-01")
    assert out["totals"]["kcal"] == 143.0 and out["items"][0]["assumption"]


def test_unknown_unit_is_an_error_payload_not_an_exception(conn, food_ids):
    out = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 1, "unit": "bowl"}],
                         local_date="2026-12-01")
    assert "error" in out and "egg" in out["known_units"]


def test_unknown_food_id_is_an_error_payload(conn):
    out = tools.log_meal(conn, [{"food_id": 999, "quantity": 1, "unit": "g"}], local_date="2026-12-01")
    assert "error" in out


def test_day_summary_reads_back_what_was_logged(conn, food_ids):
    tools.log_meal(conn, [{"food_id": food_ids["roti"], "quantity": 2, "unit": "roti"}],
                   slot="lunch", local_date="2026-12-01")
    s = tools.get_day_summary(conn, "2026-12-01")
    assert s["totals"]["kcal"] == 237.6 and "lunch" in s["by_slot"]
