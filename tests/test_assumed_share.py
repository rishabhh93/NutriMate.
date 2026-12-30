"""The midnight "Heads up" counts only calories whose AMOUNT was guessed (piece/bowl), never food given in grams.

Background (Dec 31): it used to count Rishabh's own ChatGPT foods as "estimates" even when he typed
grams, so 250 g chicken + 2 roti + a bowl of sabzi read "77% estimates". Made-up numbers below.
"""
from nutrimate import foods, meals, reports, tools

DAY = "2026-12-01"


def _my_estimate(conn):
    # one of his own ChatGPT foods (source chatgpt_est), like "Chicken breast (cooked)"
    return foods.add_food(conn, name="Chicken breast (cooked)", aliases="", source="chatgpt_est",
                          kcal_100g=165, protein_100g=31, carb_100g=0, fat_100g=3.6)


def test_grams_only_day_has_no_heads_up_even_for_own_estimates(conn, food_ids):
    chicken = _my_estimate(conn)
    meals.log_meal(conn, items=[{"food_id": chicken, "quantity": 250, "unit": "g"},
                                {"food_id": food_ids["roti"], "quantity": 70, "unit": "g"}],
                   slot="dinner", local_date=DAY)
    t = reports.day_totals(conn, DAY)
    assert t["assumed_kcal_share"] == 0.0
    assert "Heads up" not in reports.render_daily(conn, DAY)


def test_guessed_portions_count_and_percentage_is_right(conn, food_ids):
    chicken = _my_estimate(conn)
    r = meals.log_meal(conn, items=[{"food_id": chicken, "quantity": 250, "unit": "g"},        # exact
                                    {"food_id": food_ids["roti"], "quantity": 2, "unit": "roti"}],  # guessed 40 g each
                       slot="dinner", local_date=DAY)
    kcal = {i["description_raw"]: i["kcal"] for i in r["items"]}
    expected = round(kcal["Roti"] / (kcal["Roti"] + kcal["Chicken breast (cooked)"]), 2)
    t = reports.day_totals(conn, DAY)
    assert t["assumed_kcal_share"] == expected > 0
    text = reports.render_daily(conn, DAY)
    assert f"Heads up: {round(expected * 100)}% of these calories use assumed portions" in text
    assert "today" not in text            # also shown for past days ("what did I eat yesterday")
    assert "Send grams" in text


def test_reply_still_shows_the_assumption_without_the_marker(conn, food_ids):
    r = tools.log_meal(conn, [{"food_id": food_ids["roti"], "quantity": 2, "unit": "roti"}],
                       slot="lunch", local_date=DAY)
    stored = conn.execute("SELECT assumptions FROM meal_item").fetchone()[0]
    assert stored.endswith(foods.ASSUMED_MARK)
    text = r["reply_text"]
    assert "1 roti = 40 g" in text and "(assumed)" not in text
