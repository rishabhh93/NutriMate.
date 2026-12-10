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


def test_log_meal_returns_ready_made_friendly_reply(conn, food_ids):
    r = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}], slot="dinner")
    text = r["reply_text"]
    assert "Rishabh" in text and "Dinner logged:" in text
    assert f"{r['totals']['kcal']:.0f} kcal" in text           # numbers come from the calculation
    dup = tools.log_meal(conn, [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}], slot="dinner")
    assert dup["duplicate"] and "Already have that one" in dup["reply_text"]


def test_edit_and_delete_round_trip(conn, food_ids):
    out = tools.log_meal(conn, [{"food_id": food_ids["roti"], "quantity": 2, "unit": "roti"}],
                         slot="lunch", local_date="2026-12-01")
    item = out["items"][0]["item_id"]
    assert tools.edit_meal_item(conn, item, quantity=3)["totals"]["kcal"] == 356.4
    assert tools.delete_meal_item(conn, item) == {"deleted_item_id": item}
    assert tools.get_day_summary(conn, "2026-12-01")["totals"]["kcal"] == 0
    assert "error" in tools.delete_meal_item(conn, item)          # second delete is an error payload


def test_saved_meal_reply_is_code_written(conn, food_ids):
    tools.save_meal(conn, "usual breakfast", [{"food_id": food_ids["egg"], "quantity": 2, "unit": "egg"}])
    out = tools.log_saved_meal(conn, "usual breakfast", slot="breakfast", local_date="2026-12-01")
    assert out["totals"]["kcal"] == 143.0 and "Breakfast logged:" in out["reply_text"]


def test_day_summary_has_reply_text(conn):
    assert "Your day, Rishabh" in tools.get_day_summary(conn, "2026-12-01")["reply_text"]


def test_skip_tool_without_a_pending_ask_is_an_error_payload(conn):
    out = tools.skip_meal(conn)
    assert "error" in out
